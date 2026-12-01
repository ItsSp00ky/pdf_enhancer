#include "MainWindow.h"

#include "DocumentProcessor.h"

#include <QApplication>
#include <QCloseEvent>
#include <QComboBox>
#include <QDesktopServices>
#include <QDragEnterEvent>
#include <QFileDialog>
#include <QFileInfo>
#include <QGridLayout>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QLabel>
#include <QMessageBox>
#include <QMimeData>
#include <QPainter>
#include <QPainterPath>
#include <QProgressBar>
#include <QPushButton>
#include <QShortcut>
#include <QRegularExpression>
#include <QDir>
#include <QSet>
#include <QTemporaryDir>
#include <QStyle>
#include <QStyleHints>
#include <QToolTip>
#include <QThreadPool>
#include <QTimer>
#include <QTreeWidget>
#include <QUrl>
#include <QVBoxLayout>
#include <QtConcurrent/QtConcurrent>

#include <map>

namespace dp = DocumentProcessor;

namespace {

// Palette: https://colorhunt.co/palette/2135553e5879d8c4b6f5efe7 as (light, dark) pairs.
// Shades between its colors and the error red are derived. Text keeps 4.5:1 and "edge" 3:1 on what is behind it.
struct Pair {
    const char* light;
    const char* dark;
};
const std::map<QString, Pair> kColors = {
    {"panel", {"#fcfaf7", "#213555"}},  {"stage", {"#ede3d9", "#15233a"}},
    {"field", {"#ffffff", "#1a2b45"}},  {"edge", {"#94806f", "#7c93b3"}},
    {"control", {"#efe6dc", "#304a70"}}, {"control_hover", {"#e3d6c9", "#3e5879"}},
    {"text", {"#213555", "#f5efe7"}},   {"muted", {"#3e5879", "#d8c4b6"}},
    {"accent", {"#213555", "#d8c4b6"}}, {"accent_hover", {"#3e5879", "#f5efe7"}},
    {"on_accent", {"#f5efe7", "#213555"}}, {"error", {"#9c3426", "#f2a99d"}},
};

QColor color(const QString& name) {
    const Pair& pair = kColors.at(name);
    return QColor(MainWindow::isDark() ? pair.dark : pair.light);
}

// Icons as lines on a 24x24 grid, drawn in the color of their role.
const std::map<QString, std::vector<std::vector<QPointF>>> kIcons = {
    {"add", {{{12, 5}, {12, 19}}, {{5, 12}, {19, 12}}}},
    {"up", {{{12, 19}, {12, 5}}, {{6, 11}, {12, 5}, {18, 11}}}},
    {"down", {{{12, 5}, {12, 19}}, {{6, 13}, {12, 19}, {18, 13}}}},
    {"remove", {{{4, 7}, {20, 7}}, {{6, 7}, {7, 20}, {17, 20}, {18, 7}}, {{9, 7}, {9, 4}, {15, 4}, {15, 7}}}},
    {"previous", {{{14, 5}, {8, 12}, {14, 19}}}},
    {"next", {{{10, 5}, {16, 12}, {10, 19}}}},
    {"drop", {{{12, 16}, {12, 4}}, {{7, 9}, {12, 4}, {17, 9}}, {{4, 15}, {4, 20}, {20, 20}, {20, 15}}}},
    {"error", {{{12, 4}, {21, 20}, {3, 20}, {12, 4}}, {{12, 10}, {12, 14}}, {{12, 17}, {12, 17.01}}}},
    {"done", {{{5, 13}, {10, 18}, {19, 7}}}},
    {"open", {{{6, 10}, {12, 16}, {18, 10}}}},
};

QPixmap drawIcon(const QString& name, const QColor& ink, int size) {
    const qreal ratio = qApp->devicePixelRatio();
    QPixmap pixmap(QSize(size, size) * ratio);
    pixmap.setDevicePixelRatio(ratio);
    pixmap.fill(Qt::transparent);
    QPainter painter(&pixmap);
    painter.setRenderHint(QPainter::Antialiasing);
    painter.scale(size / 24.0, size / 24.0);
    painter.setPen(QPen(ink, 2, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    for (const auto& line : kIcons.at(name)) {
        QPainterPath path(line.front());
        for (size_t i = 1; i < line.size(); ++i) {
            path.lineTo(line[i]);
        }
        painter.drawPath(path);
    }
    return pixmap;
}

QIcon icon(const QString& name, const QString& ink) {
    QIcon result(drawIcon(name, color(ink), 18));
    result.addPixmap(drawIcon(name, color("edge"), 18), QIcon::Disabled);
    return result;
}

QString countText(int pages) {
    return pages == 1 ? QStringLiteral("1 page") : QString("%1 pages").arg(pages);
}

// Names an icon button on keyboard focus too, as on hover.
class FocusTips : public QObject {
public:
    bool eventFilter(QObject* watched, QEvent* event) override {
        auto* widget = qobject_cast<QWidget*>(watched);
        if (widget && event->type() == QEvent::FocusIn) {
            const auto reason = static_cast<QFocusEvent*>(event)->reason();
            if (reason == Qt::TabFocusReason || reason == Qt::BacktabFocusReason || reason == Qt::OtherFocusReason) {
                QToolTip::showText(widget->mapToGlobal(QPoint(0, widget->height() + 4)), widget->toolTip(), widget);
            }
        } else if (widget && event->type() == QEvent::FocusOut) {
            QToolTip::hideText();
        }
        return false;
    }
};

QPushButton* button(QWidget* parent, const QString& kind, const QString& text, const QString& tip = {}) {
    auto* b = new QPushButton(text, parent);
    b->setProperty("kind", kind);
    b->setCursor(Qt::PointingHandCursor);
    b->setFocusPolicy(Qt::StrongFocus);
    if (!tip.isEmpty()) {
        b->setToolTip(tip);
        b->setAccessibleName(tip);
        static FocusTips tips;
        b->installEventFilter(&tips);
    }
    return b;
}

constexpr int kPath = Qt::UserRole, kPages = Qt::UserRole + 1, kError = Qt::UserRole + 2;

const QStringList kQuality = {"Draft (100 DPI)", "Standard (200 DPI)", "High (300 DPI)", "Maximum (400 DPI)"};
const int kQualityDpi[] = {100, 200, 300, 400};

}  // namespace

// --- Preview stage ---

PreviewStage::PreviewStage(QWidget* parent) : QWidget(parent) {
    addButton_ = button(this, "primary", "Add files");
    addButton_->setMinimumSize(150, 44);
}

void PreviewStage::showPage(const QImage& page) {
    page_ = page;
    message_.clear();
    empty_ = false;
    addButton_->hide();
    update();
}

void PreviewStage::showMessage(const QString& message) {
    page_ = {};
    message_ = message;
    empty_ = false;
    addButton_->hide();
    update();
}

void PreviewStage::showEmpty() {
    page_ = {};
    empty_ = true;
    addButton_->setVisible(!dropping_);
    resizeEvent(nullptr);
    update();
}

void PreviewStage::setDropping(bool dropping) {
    dropping_ = dropping;
    if (empty_) {
        addButton_->setVisible(!dropping);
    }
    update();
}

void PreviewStage::resizeEvent(QResizeEvent*) {
    addButton_->adjustSize();
    addButton_->move((width() - addButton_->width()) / 2, height() / 2 - 90 + 126);
}

void PreviewStage::paintEvent(QPaintEvent*) {
    QPainter p(this);
    p.setRenderHint(QPainter::Antialiasing);
    p.setRenderHint(QPainter::SmoothPixmapTransform);
    const QRectF area = rect();
    const QPointF middle = area.center();

    const auto write = [&](qreal y, const QString& text, int px, const QString& ink, bool bold = false) {
        QFont font = this->font();
        font.setPixelSize(px);
        font.setBold(bold);
        p.setFont(font);
        p.setPen(color(ink));
        p.drawText(QRectF(32, y - px, width() - 64, px * 2.2), Qt::AlignHCenter | Qt::AlignVCenter | Qt::TextWordWrap, text);
    };

    if (empty_) {
        QPen dash(color(dropping_ ? "accent" : "edge"), 2, Qt::DashLine);
        dash.setDashPattern({3, 3});
        p.setPen(dash);
        p.setBrush(dropping_ ? color("control") : Qt::transparent);
        p.drawRoundedRect(area.adjusted(16, 16, -16, -16), 12, 12);
        const qreal top = middle.y() - 90;
        p.drawPixmap(QPointF(middle.x() - 24, top - 24), drawIcon("drop", color("muted"), 48));
        write(top + 56, "Drop PDFs or photos here", 20, "text", true);
        write(top + 86, "Get back clean, straight, black and white pages.", 14, "muted");
        if (!dropping_) {
            write(top + 178, "or press Ctrl+O", 13, "muted");
        }
        return;
    }
    if (!page_.isNull()) {
        const qreal pad = 20;
        const QSizeF fitted = QSizeF(page_.size()).scaled(area.size() - QSizeF(2 * pad, 2 * pad), Qt::KeepAspectRatio);
        const QRectF target(middle - QPointF(fitted.width() / 2, fitted.height() / 2), fitted);
        if (MainWindow::isDark()) {  // shadows vanish on a dark background: a thin light edge instead
            p.setPen(color("edge"));
            p.drawRect(target.adjusted(-0.5, -0.5, 0.5, 0.5));
        } else {
            p.setPen(Qt::NoPen);
            for (int i = 6; i >= 1; --i) {
                QColor shadow = color("text");
                shadow.setAlpha(9);
                p.setBrush(shadow);
                p.drawRoundedRect(target.adjusted(-i, -i + 4, i, i + 4), i, i);
            }
        }
        p.drawImage(target, page_);
    } else {
        write(middle.y(), message_, 16, "muted");
    }
    if (dropping_) {
        p.setPen(QPen(color("accent"), 3));
        p.setBrush(Qt::NoBrush);
        p.drawRect(area.adjusted(1.5, 1.5, -1.5, -1.5));
    }
}

// --- Main window ---

MainWindow::MainWindow(QWidget* parent) : QMainWindow(parent) {
    setWindowTitle("PDF Enhancer");
    resize(1100, 740);
    setMinimumSize(780, 600);
    setAcceptDrops(true);
    const QString appDir = QApplication::applicationDirPath();
    for (const QString& name : {"/scanner.png", "/scanner.ico"}) {
        if (QFileInfo::exists(appDir + name)) {
            setWindowIcon(QIcon(appDir + name));
            break;
        }
    }
    buildUi();
    applyTheme();
#if QT_VERSION >= QT_VERSION_CHECK(6, 5, 0)
    connect(QGuiApplication::styleHints(), &QStyleHints::colorSchemeChanged, this, &MainWindow::applyTheme);
#endif
    connect(&conversion_, &QFutureWatcher<dp::ConvertResult>::finished, this, &MainWindow::conversionDone);
    refresh();
    showSummary();
}

MainWindow::~MainWindow() {
    closing_ = true;
    if (cancelFlag_) {
        *cancelFlag_ = true;
    }
    QThreadPool::globalInstance()->waitForDone();
}

bool MainWindow::isDark() {
#if QT_VERSION >= QT_VERSION_CHECK(6, 5, 0)
    const auto scheme = QGuiApplication::styleHints()->colorScheme();
    if (scheme != Qt::ColorScheme::Unknown) {
        return scheme == Qt::ColorScheme::Dark;
    }
#endif
    return QGuiApplication::palette().color(QPalette::Window).lightness() < 128;
}

void MainWindow::buildUi() {
    auto* central = new QWidget(this);
    auto* columns = new QHBoxLayout(central);
    columns->setContentsMargins(0, 0, 0, 0);
    columns->setSpacing(0);

    // Sidebar: the files, the options and the one primary action.
    auto* side = new QFrame(central);
    side->setObjectName("sidebar");
    side->setFixedWidth(352);
    auto* s = new QVBoxLayout(side);
    s->setContentsMargins(20, 16, 20, 12);
    s->setSpacing(0);

    auto* head = new QHBoxLayout();
    auto* title = new QLabel("Files", side);
    title->setObjectName("title");
    head->addWidget(title);
    head->addStretch();
    addButton_ = button(side, "normal", "Add files");
    addButton_->setProperty("icon_name", "add");
    head->addWidget(addButton_);
    s->addLayout(head);
    s->addSpacing(8);

    list_ = new QTreeWidget(side);
    list_->setColumnCount(2);
    list_->setHeaderHidden(true);
    list_->setRootIsDecorated(false);
    list_->setUniformRowHeights(true);
    list_->setSelectionMode(QAbstractItemView::ExtendedSelection);
    list_->setAccessibleName("Files to clean up, in page order");
    list_->header()->setStretchLastSection(false);
    list_->header()->setSectionResizeMode(0, QHeaderView::Stretch);
    list_->header()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
    list_->setTextElideMode(Qt::ElideMiddle);
    s->addWidget(list_, 1);
    s->addSpacing(4);

    auto* tools = new QHBoxLayout();
    tools->setContentsMargins(0, 0, 0, 0);
    upButton_ = button(side, "plain", "", "Move up (Alt+Up)");
    downButton_ = button(side, "plain", "", "Move down (Alt+Down)");
    removeButton_ = button(side, "plain", "", "Remove from the list (Delete)");
    upButton_->setProperty("icon_name", "up");
    downButton_->setProperty("icon_name", "down");
    removeButton_->setProperty("icon_name", "remove");
    tools->addWidget(upButton_);
    tools->addWidget(downButton_);
    tools->addStretch();
    tools->addWidget(removeButton_);
    s->addLayout(tools);
    s->addSpacing(12);

    auto* options = new QGridLayout();
    options->setHorizontalSpacing(12);
    paperBox_ = new QComboBox(side);
    paperBox_->addItems(dp::paperChoices());
    qualityBox_ = new QComboBox(side);
    qualityBox_->addItems(kQuality);
    qualityBox_->setCurrentIndex(1);
    int row = 0;
    for (auto [label, box] : {std::pair{"Page size", paperBox_}, std::pair{"Quality", qualityBox_}}) {
        auto* caption = new QLabel(label, side);
        caption->setObjectName("caption");
        caption->setBuddy(box);
        box->setAccessibleName(label);
        box->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
        options->addWidget(caption, row, 0);
        options->addWidget(box, row, 1);
        ++row;
    }
    options->setVerticalSpacing(8);
    options->setColumnStretch(1, 1);
    s->addLayout(options);
    s->addSpacing(20);

    saveButton_ = button(side, "primary", "Save PDF");
    saveButton_->setMinimumHeight(44);
    s->addWidget(saveButton_);
    s->addSpacing(8);
    // Always in the layout, so that starting to save moves nothing; invisible until then.
    progress_ = new QProgressBar(side);
    progress_->setTextVisible(false);
    progress_->setFixedHeight(6);
    progress_->setRange(0, 1000);
    s->addWidget(progress_);
    s->addSpacing(8);

    auto* statusRow = new QHBoxLayout();
    statusRow->setSpacing(8);
    statusIcon_ = new QLabel(side);
    statusIcon_->setFixedSize(18, 18);
    status_ = new QLabel(side);
    status_->setObjectName("status");
    status_->setWordWrap(true);
    status_->setMinimumHeight(40);
    status_->setAlignment(Qt::AlignTop | Qt::AlignLeft);
    status_->setTextInteractionFlags(Qt::TextSelectableByMouse);
    statusRow->addWidget(statusIcon_, 0, Qt::AlignTop);
    statusRow->addWidget(status_, 1);
    s->addLayout(statusRow);
    s->addSpacing(4);

    auto* github = button(side, "link", "View on GitHub");
    s->addWidget(github, 0, Qt::AlignLeft);

    // Stage: the previewed page.
    auto* right = new QFrame(central);
    right->setObjectName("stage");
    auto* r = new QVBoxLayout(right);
    r->setContentsMargins(8, 16, 8, 16);
    r->setSpacing(0);
    fileName_ = new QLabel(right);
    fileName_->setObjectName("caption");
    fileName_->setAlignment(Qt::AlignCenter);
    r->addWidget(fileName_);
    stage_ = new PreviewStage(right);
    stage_->setAccessibleName("Preview of the cleaned page");
    r->addWidget(stage_, 1);
    nav_ = new QFrame(right);
    nav_->setObjectName("nav");
    auto* n = new QHBoxLayout(nav_);
    n->setContentsMargins(11, 6, 11, 6);
    n->setSpacing(4);
    prevButton_ = button(nav_, "plain", "", "Previous page (Alt+Left)");
    nextButton_ = button(nav_, "plain", "", "Next page (Alt+Right)");
    prevButton_->setProperty("icon_name", "previous");
    nextButton_->setProperty("icon_name", "next");
    pageLabel_ = new QLabel(nav_);
    pageLabel_->setMinimumWidth(120);
    pageLabel_->setAlignment(Qt::AlignCenter);
    n->addWidget(prevButton_);
    n->addWidget(pageLabel_);
    n->addWidget(nextButton_);
    r->addWidget(nav_, 0, Qt::AlignHCenter);

    columns->addWidget(side);
    columns->addWidget(right, 1);
    setCentralWidget(central);

    for (QPushButton* b : {upButton_, downButton_, removeButton_, prevButton_, nextButton_}) {
        b->setFixedSize(40, 36);
    }
    for (QPushButton* b : {addButton_, stage_->addButton()}) {
        connect(b, &QPushButton::clicked, this, &MainWindow::browseFiles);
    }
    connect(upButton_, &QPushButton::clicked, this, [this] { moveSelected(-1); });
    connect(downButton_, &QPushButton::clicked, this, [this] { moveSelected(1); });
    connect(removeButton_, &QPushButton::clicked, this, &MainWindow::removeSelected);
    connect(prevButton_, &QPushButton::clicked, this, [this] { turnPage(-1); });
    connect(nextButton_, &QPushButton::clicked, this, [this] { turnPage(1); });
    connect(saveButton_, &QPushButton::clicked, this, &MainWindow::saveOrCancel);
    connect(github, &QPushButton::clicked, this, [] { QDesktopServices::openUrl(QUrl("https://github.com/ItsSp00ky/pdf_enhancer")); });
    connect(list_, &QTreeWidget::itemSelectionChanged, this, &MainWindow::onSelectionChanged);
    for (QComboBox* box : {paperBox_, qualityBox_}) {
        connect(box, &QComboBox::currentIndexChanged, this, &MainWindow::requestPreview);
    }

    const auto shortcut = [this](const QKeySequence& keys, QWidget* scope, auto action) {
        auto* sc = new QShortcut(keys, scope ? scope : this);
        sc->setContext(scope ? Qt::WidgetShortcut : Qt::WindowShortcut);
        connect(sc, &QShortcut::activated, this, action);
    };
    shortcut(QKeySequence::Open, nullptr, [this] { browseFiles(); });
    shortcut(QKeySequence::Save, nullptr, [this] { if (!busy() && list_->topLevelItemCount()) saveOrCancel(); });
    shortcut(Qt::Key_Escape, nullptr, [this] { cancel(); });
    shortcut(Qt::ALT | Qt::Key_Left, nullptr, [this] { turnPage(-1); });
    shortcut(Qt::ALT | Qt::Key_Right, nullptr, [this] { turnPage(1); });
    shortcut(Qt::Key_Delete, list_, [this] { removeSelected(); });
    shortcut(Qt::ALT | Qt::Key_Up, list_, [this] { moveSelected(-1); });
    shortcut(Qt::ALT | Qt::Key_Down, list_, [this] { moveSelected(1); });
}

void MainWindow::applyTheme() {
    QString css = R"(
        QWidget { color: TEXT; font-size: 14px; }
        #sidebar { background: PANEL; }
        #stage { background: STAGE; }
        #title { font-size: 20px; font-weight: bold; }
        #caption { color: MUTED; font-size: 13px; }
        #status { color: MUTED; font-size: 13px; }
        #status[kind="error"] { color: ERROR; }
        #nav { background: PANEL; border-radius: 14px; }
        QTreeWidget { background: FIELD; border: 1px solid EDGE; border-radius: 10px; padding: 6px; outline: 0; }
        QTreeWidget:focus { border: 2px solid ACCENT; padding: 5px; }
        QTreeWidget::item { padding: 6px 2px; border: 0; }
        QTreeWidget::item:selected { background: ACCENT; color: ON_ACCENT; }
        QScrollBar:vertical { background: FIELD; width: 8px; margin: 4px 0; }
        QScrollBar::handle:vertical { background: EDGE; border-radius: 4px; min-height: 24px; }
        QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
        QPushButton { border: 2px solid transparent; border-radius: 8px; padding: 6px 14px; }
        QPushButton[kind="normal"] { background: CONTROL; }
        QPushButton[kind="normal"]:hover { background: CONTROL_HOVER; }
        QPushButton[kind="plain"] { background: transparent; padding: 6px; }
        QPushButton[kind="plain"]:hover { background: CONTROL; }
        QPushButton[kind="primary"] { background: ACCENT; color: ON_ACCENT; font-size: 15px; font-weight: bold; border-radius: 10px; }
        QPushButton[kind="primary"]:hover { background: ACCENT_HOVER; }
        QPushButton[kind="primary"]:disabled { background: CONTROL; color: EDGE; }
        QPushButton[kind="link"] { background: transparent; text-decoration: underline; font-size: 12px; padding: 4px 6px; }
        QPushButton:disabled { color: EDGE; }
        QPushButton:focus { border: 2px solid ACCENT; }
        QPushButton[kind="primary"]:focus { border: 2px solid PANEL; }
        QComboBox { background: FIELD; border: 1px solid EDGE; border-radius: 8px; padding: 8px 10px; }
        QComboBox:focus { border: 2px solid ACCENT; padding: 7px 9px; }
        QComboBox:disabled { background: CONTROL; color: MUTED; }
        QComboBox::drop-down { border: 0; width: 28px; }
        QComboBox::down-arrow { image: url(ARROW); width: 16px; height: 16px; }
        QComboBox QAbstractItemView { background: FIELD; color: TEXT; selection-background-color: ACCENT;
                                      selection-color: ON_ACCENT; border: 1px solid EDGE; outline: 0; }
        QProgressBar { background: transparent; border: 0; border-radius: 3px; }
        QProgressBar[busy="true"] { background: CONTROL; }
        QProgressBar::chunk { background: transparent; border-radius: 3px; }
        QProgressBar[busy="true"]::chunk { background: ACCENT; }
        QToolTip { background: ACCENT; color: ON_ACCENT; border: 0; padding: 4px 8px; }
    )";
    for (const auto& entry : kColors) {
        css.replace(QRegularExpression("\\b" + entry.first.toUpper() + "\\b"), color(entry.first).name());
    }
    // A style sheet can only draw the dropdown arrow from a file.
    static QTemporaryDir icons;
    const QString arrow = icons.filePath(isDark() ? "arrow-dark.png" : "arrow-light.png");
    drawIcon("open", color("text"), 16).save(arrow);
    css.replace("ARROW", QDir::fromNativeSeparators(arrow));
    setStyleSheet(css);
    for (QPushButton* b : findChildren<QPushButton*>()) {
        const QString name = b->property("icon_name").toString();
        if (!name.isEmpty()) {
            b->setIcon(icon(name, b->property("kind") == "primary" ? "on_accent" : "text"));
        }
    }
    stage_->addButton()->setIcon(icon("add", "on_accent"));
    statusIcon_->setPixmap(statusKind_.isEmpty() ? QPixmap() : drawIcon(statusKind_, color(statusKind_ == "error" ? "error" : "muted"), 18));
    stage_->update();
}

void MainWindow::changeEvent(QEvent* event) {
    QMainWindow::changeEvent(event);
    if (event->type() == QEvent::ApplicationPaletteChange && stage_) {
        applyTheme();
    }
}

QList<QTreeWidgetItem*> MainWindow::rows() const {
    QList<QTreeWidgetItem*> items;
    for (int i = 0; i < list_->topLevelItemCount(); ++i) {
        items << list_->topLevelItem(i);
    }
    return items;
}

int MainWindow::totalPages() const {
    int total = 0;
    for (auto* row : rows()) {
        total += std::max(0, row->data(0, kPages).toInt());
    }
    return total;
}

std::optional<std::pair<QString, int>> MainWindow::locatePage() const {
    int number = pageIndex_;
    for (auto* row : rows()) {
        const int pages = std::max(0, row->data(0, kPages).toInt());
        if (number < pages) {
            return std::pair{row->data(0, kPath).toString(), number};
        }
        number -= pages;
    }
    return std::nullopt;
}

int MainWindow::dpi() const {
    return kQualityDpi[std::max(0, qualityBox_->currentIndex())];
}

QString MainWindow::paper() const {
    return paperBox_->currentText();
}

void MainWindow::setStatus(const QString& text, const QString& kind) {
    statusKind_ = kind;
    status_->setText(text);
    status_->setProperty("kind", kind);
    status_->style()->unpolish(status_);
    status_->style()->polish(status_);
    statusIcon_->setPixmap(kind.isEmpty() ? QPixmap() : drawIcon(kind, color(kind == "error" ? "error" : "muted"), 18));
    statusIcon_->setVisible(!kind.isEmpty());
}

void MainWindow::refresh() {
    const bool selected = !list_->selectedItems().isEmpty();
    const int total = totalPages();
    addButton_->setEnabled(!busy());
    stage_->addButton()->setEnabled(!busy());
    for (QPushButton* b : {upButton_, downButton_, removeButton_}) {
        b->setEnabled(selected && !busy());
    }
    paperBox_->setEnabled(!busy());
    qualityBox_->setEnabled(!busy());

    const bool turning = prevButton_->hasFocus() || nextButton_->hasFocus();
    prevButton_->setEnabled(pageIndex_ > 0);
    nextButton_->setEnabled(pageIndex_ < total - 1);
    if (turning && !prevButton_->hasFocus() && !nextButton_->hasFocus()) {
        // A button that just disabled itself must not take the focus with it.
        (nextButton_->isEnabled() ? nextButton_ : prevButton_->isEnabled() ? prevButton_ : static_cast<QWidget*>(list_))->setFocus();
    }

    const bool stopping = busy() && cancelFlag_ && *cancelFlag_;
    saveButton_->setEnabled(list_->topLevelItemCount() > 0 && !stopping);
    saveButton_->setText(busy() ? (stopping ? "Stopping…" : "Cancel") : "Save PDF");
    progress_->setProperty("busy", busy());
    progress_->style()->unpolish(progress_);
    progress_->style()->polish(progress_);

    pageLabel_->setText(total ? QString("Page %1 of %2").arg(pageIndex_ + 1).arg(total) : QString());
    const auto place = locatePage();
    fileName_->setText(place ? QFileInfo(place->first).fileName() : QString());
    nav_->setVisible(total > 0);
    fileName_->setVisible(total > 0);
}

void MainWindow::showSummary() {
    const auto all = rows();
    for (auto* row : all) {
        if (!row->data(0, kError).toString().isEmpty()) {
            setStatus(row->data(0, kError).toString(), "error");
            return;
        }
    }
    if (all.isEmpty()) {
        setStatus("Add the pages you want to clean up.");
    } else if (std::any_of(all.begin(), all.end(), [](auto* row) { return row->data(0, kPages).toInt() < 0; })) {
        setStatus("Reading files…");
    } else {
        setStatus(QString("Ready to save %1.").arg(countText(totalPages())));
    }
}

void MainWindow::browseFiles() {
    if (busy() || asking_) {
        return;
    }
    asking_ = true;
    const QStringList files = QFileDialog::getOpenFileNames(this, "Add PDFs or photos", {}, dp::fileFilter());
    asking_ = false;
    addFiles(files);
}

void MainWindow::addFiles(const QStringList& paths) {
    if (paths.isEmpty()) {
        return;
    }
    if (busy()) {
        setStatus("Wait for the current PDF to finish, or cancel it, before adding files.", "error");
        return;
    }
    QSet<QString> known;
    for (auto* row : rows()) {
        known << QFileInfo(row->data(0, kPath).toString()).absoluteFilePath();
    }
    QStringList added, skipped, missing;
    for (const QString& path : paths) {
        const QFileInfo info(path);
        const QString absolute = info.absoluteFilePath();
        if (!info.exists()) {
            missing << info.fileName();
        } else if (!dp::isSupported(path) || !info.isFile()) {
            skipped << info.fileName();
        } else if (!known.contains(absolute)) {
            known << absolute;
            auto* row = new QTreeWidgetItem(list_, {info.fileName(), "…"});
            row->setData(0, kPath, absolute);
            row->setData(0, kPages, -1);
            row->setToolTip(0, absolute);
            row->setTextAlignment(1, Qt::AlignRight | Qt::AlignVCenter);
            added << absolute;
        }
    }
    showSummary();
    if (!missing.isEmpty()) {
        setStatus(missing.size() == 1 ? missing[0] + " can't be found. It may have been moved or deleted."
                                      : QString("%1 items can't be found. They may have been moved or deleted.").arg(missing.size()),
                  "error");
    } else if (!skipped.isEmpty()) {
        setStatus(QString("Skipped %1. Add PDF, JPG, PNG, BMP or TIFF files.")
                      .arg(skipped.size() == 1 ? skipped[0] : QString("%1 items").arg(skipped.size())),
                  "error");
    } else if (added.isEmpty()) {
        setStatus("Those files are already in the list.");
    }
    refresh();
    const bool keepStatus = !missing.isEmpty() || !skipped.isEmpty();
    for (const QString& path : added) {
        QThreadPool::globalInstance()->start([this, path, keepStatus] {
            int pages = 0;
            QString error;
            try {
                pages = dp::countPages(path);
            } catch (const dp::SourceError& e) {
                error = e.message;
            }
            QMetaObject::invokeMethod(this, [this, path, pages, error, keepStatus] {
                counted(path, pages, error);
                if (!keepStatus && !busy()) {
                    showSummary();
                }
            }, Qt::QueuedConnection);
        });
    }
}

void MainWindow::counted(const QString& path, int pages, const QString& error) {
    for (auto* row : rows()) {
        if (row->data(0, kPath).toString() == path && row->data(0, kPages).toInt() < 0) {
            const bool hadPages = totalPages() > 0;
            row->setData(0, kPages, error.isEmpty() ? pages : 0);
            row->setData(0, kError, error);
            row->setText(1, error.isEmpty() ? countText(pages) : "Can't open");
            for (int column : {0, 1}) {
                row->setForeground(column, error.isEmpty() ? QBrush() : QBrush(color("error")));
            }
            refresh();
            if (!hadPages) {
                requestPreview();
            }
            return;
        }
    }
}

void MainWindow::removeSelected() {
    if (busy() || list_->selectedItems().isEmpty()) {
        return;
    }
    const auto shown = locatePage();
    int position = list_->indexOfTopLevelItem(list_->selectedItems().first());
    for (auto* row : list_->selectedItems()) {
        position = std::min(position, list_->indexOfTopLevelItem(row));
        delete row;
    }
    if (list_->topLevelItemCount()) {
        auto* row = list_->topLevelItem(std::min(position, list_->topLevelItemCount() - 1));
        list_->setCurrentItem(row);
    }
    afterListChange(shown);
    showSummary();
}

void MainWindow::moveSelected(int step) {
    if (busy()) {
        return;
    }
    QList<int> indexes;
    for (auto* row : list_->selectedItems()) {
        indexes << list_->indexOfTopLevelItem(row);
    }
    std::sort(indexes.begin(), indexes.end());
    if (indexes.isEmpty() || (step < 0 ? indexes.first() == 0 : indexes.last() == list_->topLevelItemCount() - 1)) {
        return;
    }
    const auto shown = locatePage();
    QList<QTreeWidgetItem*> moved;
    if (step > 0) {
        std::reverse(indexes.begin(), indexes.end());
    }
    for (int index : indexes) {
        auto* row = list_->takeTopLevelItem(index);
        list_->insertTopLevelItem(index + step, row);
        moved << row;
    }
    list_->clearSelection();
    for (auto* row : moved) {
        row->setSelected(true);
    }
    list_->setCurrentItem(moved.last(), 0, QItemSelectionModel::NoUpdate);
    afterListChange(shown);
}

void MainWindow::afterListChange(const std::optional<std::pair<QString, int>>& shown) {
    pageIndex_ = std::max(0, std::min(pageIndex_, totalPages() - 1));
    int first = 0;
    for (auto* row : rows()) {
        if (shown && row->data(0, kPath).toString() == shown->first) {
            pageIndex_ = first + shown->second;
        }
        first += std::max(0, row->data(0, kPages).toInt());
    }
    refresh();
    requestPreview();
}

void MainWindow::onSelectionChanged() {
    const auto selection = list_->selectedItems();
    if (selection.size() == 1) {
        int first = 0;
        for (auto* row : rows()) {
            const int pages = std::max(0, row->data(0, kPages).toInt());
            if (row == selection.first()) {
                if (!row->data(0, kError).toString().isEmpty() && !busy()) {
                    setStatus(row->data(0, kError).toString(), "error");
                }
                if (pages && !(first <= pageIndex_ && pageIndex_ < first + pages)) {
                    pageIndex_ = first;
                    requestPreview();
                }
                break;
            }
            first += pages;
        }
    }
    refresh();
}

void MainWindow::turnPage(int step) {
    const int target = pageIndex_ + step;
    if (target >= 0 && target < totalPages()) {
        pageIndex_ = target;
        refresh();
        requestPreview();
    }
}

void MainWindow::requestPreview() {
    const auto place = locatePage();
    std::optional<PreviewRequest> wanted;
    if (place) {
        wanted = PreviewRequest{place->first, place->second, dpi(), paper()};
    }
    if (wanted && wanted == previewWanted_ && (previewRunning_ || hasPreview_)) {
        return;
    }
    previewWanted_ = wanted;
    hasPreview_ = false;
    if (list_->topLevelItemCount() == 0) {
        stage_->showEmpty();
    } else {
        stage_->showMessage(wanted ? "Working…" : "");
    }
    if (wanted && !previewRunning_) {
        startPreview();
    }
}

void MainWindow::startPreview() {
    previewRunning_ = true;
    const PreviewRequest request = *previewWanted_;  // a snapshot: the worker never reads a widget
    QThreadPool::globalInstance()->start([this, request] {
        QImage image;
        QString error;
        try {
            const auto page = dp::processPage(dp::loadPage(request.path, request.index, request.dpi), request.dpi, request.paper);
            image = QImage(page.binary.data, page.binary.cols, page.binary.rows, static_cast<int>(page.binary.step),
                           QImage::Format_Grayscale8).copy();
        } catch (const dp::SourceError& e) {
            error = e.message;
        } catch (const std::exception&) {
            error = QFileInfo(request.path).fileName() + " could not be processed.";
        }
        QMetaObject::invokeMethod(this, [this, request, image, error] { previewDone(request, image, error); }, Qt::QueuedConnection);
    });
}

void MainWindow::previewDone(const PreviewRequest& request, const QImage& image, const QString& error) {
    previewRunning_ = false;
    if (closing_) {
        return;
    }
    if (!previewWanted_ || !(request == *previewWanted_)) {
        if (previewWanted_) {
            startPreview();
        }
        return;
    }
    if (!error.isEmpty()) {
        stage_->showMessage("This page can't be previewed");
        for (auto* row : rows()) {
            if (row->data(0, kPath).toString() == request.path) {  // found only by decoding it; saving would fail too
                row->setData(0, kError, error);
                row->setText(1, "Can't open");
                row->setForeground(0, color("error"));
                row->setForeground(1, color("error"));
            }
        }
        if (!busy()) {
            setStatus(error, "error");
        }
        return;
    }
    hasPreview_ = true;
    stage_->showPage(image);
}

void MainWindow::saveOrCancel() {
    if (busy()) {
        cancel();
        return;
    }
    if (asking_ || list_->topLevelItemCount() == 0) {
        return;
    }
    for (auto* row : rows()) {
        if (!row->data(0, kError).toString().isEmpty()) {
            setStatus(row->data(0, kError).toString() + " Remove it from the list to save the rest.", "error");
            return;
        }
    }
    const QFileInfo first(rows().first()->data(0, kPath).toString());
    asking_ = true;
    const QString output = QFileDialog::getSaveFileName(this, "Save Scanned PDF As",
                                                        first.absoluteDir().filePath(first.completeBaseName() + "_scanned.pdf"),
                                                        "PDF files (*.pdf)");
    asking_ = false;
    if (output.isEmpty() || busy()) {
        return;
    }
    QStringList paths;
    for (auto* row : rows()) {
        paths << row->data(0, kPath).toString();
    }
    if (dp::isSource(output, paths)) {
        setStatus("That would overwrite one of your source files. Choose a different name.", "error");
        return;
    }

    cancelFlag_ = std::make_shared<std::atomic<bool>>(false);
    outputPath_ = output;
    converting_ = true;
    progress_->setValue(0);
    setStatus("Starting…");
    refresh();
    const auto flag = cancelFlag_;
    const int dots = dpi();
    const QString size = paper();
    conversion_.setFuture(QtConcurrent::run([this, paths, dots, size, output, flag] {
        auto result = dp::convert(paths, dots, size, output,
            [this](int done, int total) {
                QMetaObject::invokeMethod(this, [this, done, total] {
                    if (busy()) {
                        progress_->setValue(done * 1000 / total);
                        setStatus(QString("Cleaning page %1 of %2…").arg(done + 1).arg(total));
                    }
                }, Qt::QueuedConnection);
            },
            [flag] { return flag->load(); });
        return result;
    }));
}

void MainWindow::cancel() {
    if (busy() && cancelFlag_) {
        *cancelFlag_ = true;
        refresh();
    }
}

void MainWindow::conversionDone() {
    if (closing_) {
        return;
    }
    const dp::ConvertResult result = conversion_.result();
    const auto finish = [this] {
        converting_ = false;
        progress_->setValue(0);
        refresh();
    };
    if (result.cancelled) {
        // Not at once: the button turns back into Save PDF under the second click of a double-click on Cancel.
        QTimer::singleShot(600, this, [this, finish] {
            finish();
            setStatus("Cancelled. Nothing was saved.");
        });
        return;
    }
    finish();
    if (!result.error.isEmpty()) {
        setStatus(result.error, "error");
        return;
    }
    setStatus(QString("Saved %1 to %2.").arg(countText(result.pages), QFileInfo(outputPath_).fileName()), "done");
    QDesktopServices::openUrl(QUrl::fromLocalFile(outputPath_));
}

void MainWindow::closeEvent(QCloseEvent* event) {
    if (busy()) {
        if (QMessageBox::question(this, "Stop saving?", "A PDF is still being saved. Stop and quit?") != QMessageBox::Yes) {
            event->ignore();
            return;
        }
        *cancelFlag_ = true;
    }
    closing_ = true;
    hide();
    conversion_.waitForFinished();  // lets a cancelled save remove its partial file
    event->accept();
}

void MainWindow::dragEnterEvent(QDragEnterEvent* event) {
    if (event->mimeData()->hasUrls() && !busy()) {
        event->acceptProposedAction();
        stage_->setDropping(true);
    }
}

void MainWindow::dragLeaveEvent(QDragLeaveEvent*) {
    stage_->setDropping(false);
}

void MainWindow::dropEvent(QDropEvent* event) {
    stage_->setDropping(false);
    QStringList paths;
    for (const QUrl& url : event->mimeData()->urls()) {
        if (url.isLocalFile()) {
            paths << url.toLocalFile();
        }
    }
    addFiles(paths);
}
