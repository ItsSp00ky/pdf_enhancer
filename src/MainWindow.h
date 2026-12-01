#pragma once

#include "DocumentProcessor.h"

#include <QFutureWatcher>
#include <QImage>
#include <QMainWindow>
#include <QStringList>

#include <atomic>
#include <memory>
#include <optional>

class QComboBox;
class QFrame;
class QLabel;
class QProgressBar;
class QPushButton;
class QTreeWidget;
class QTreeWidgetItem;

// The preview: an empty drop area, a message, or the enhanced page on a soft shadow.
class PreviewStage : public QWidget {
    Q_OBJECT
public:
    explicit PreviewStage(QWidget* parent = nullptr);
    void showPage(const QImage& page);
    void showMessage(const QString& message);
    void showEmpty();
    void setDropping(bool dropping);
    QPushButton* addButton() const { return addButton_; }

protected:
    void paintEvent(QPaintEvent* event) override;
    void resizeEvent(QResizeEvent* event) override;

private:
    QImage page_;
    QString message_;
    bool empty_{true};
    bool dropping_{false};
    QPushButton* addButton_{nullptr};
};

class MainWindow : public QMainWindow {
    Q_OBJECT
public:
    explicit MainWindow(QWidget* parent = nullptr);
    ~MainWindow() override;

    void addFiles(const QStringList& paths);
    static bool isDark();

protected:
    void changeEvent(QEvent* event) override;
    void closeEvent(QCloseEvent* event) override;
    void dragEnterEvent(QDragEnterEvent* event) override;
    void dragLeaveEvent(QDragLeaveEvent* event) override;
    void dropEvent(QDropEvent* event) override;

private:
    struct PreviewRequest {
        QString path;
        int index;
        int dpi;
        QString paper;
        bool operator==(const PreviewRequest& o) const {
            return path == o.path && index == o.index && dpi == o.dpi && paper == o.paper;
        }
    };

    void buildUi();
    void applyTheme();
    void browseFiles();
    void saveOrCancel();
    void cancel();
    void removeSelected();
    void moveSelected(int step);
    void turnPage(int step);
    void onSelectionChanged();
    void counted(const QString& path, int pages, const QString& error);
    void requestPreview();
    void startPreview();
    void previewDone(const PreviewRequest& request, const QImage& image, const QString& error);
    void conversionDone();
    void refresh();
    void showSummary();
    void setStatus(const QString& text, const QString& kind = {});
    void afterListChange(const std::optional<std::pair<QString, int>>& shown);

    QList<QTreeWidgetItem*> rows() const;
    int totalPages() const;
    std::optional<std::pair<QString, int>> locatePage() const;
    int dpi() const;
    QString paper() const;
    bool busy() const { return converting_; }

    QTreeWidget* list_{nullptr};
    QPushButton* addButton_{nullptr};
    QPushButton* upButton_{nullptr};
    QPushButton* downButton_{nullptr};
    QPushButton* removeButton_{nullptr};
    QComboBox* paperBox_{nullptr};
    QComboBox* qualityBox_{nullptr};
    QPushButton* saveButton_{nullptr};
    QProgressBar* progress_{nullptr};
    QLabel* statusIcon_{nullptr};
    QLabel* status_{nullptr};
    QLabel* fileName_{nullptr};
    PreviewStage* stage_{nullptr};
    QFrame* nav_{nullptr};
    QPushButton* prevButton_{nullptr};
    QPushButton* nextButton_{nullptr};
    QLabel* pageLabel_{nullptr};
    QString statusKind_;

    int pageIndex_{0};
    bool hasPreview_{false};
    std::optional<PreviewRequest> previewWanted_;
    bool previewRunning_{false};
    bool asking_{false};  // a file dialog is open
    bool converting_{false};
    bool closing_{false};
    std::shared_ptr<std::atomic<bool>> cancelFlag_;
    QString outputPath_;
    QFutureWatcher<DocumentProcessor::ConvertResult> conversion_;
};
