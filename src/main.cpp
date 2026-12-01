#include "MainWindow.h"

#include <QApplication>
#include <QStyleFactory>
#include <QTimer>

int main(int argc, char* argv[]) {
    QApplication app(argc, argv);
    QApplication::setApplicationName("PDF Enhancer");
    // One look everywhere; the colors come from MainWindow's style sheet.
    QApplication::setStyle(QStyleFactory::create("Fusion"));
    MainWindow window;
    window.show();
    // Files passed by the desktop ("Open with"), once the event loop runs.
    QStringList paths = QApplication::arguments().mid(1);
    QTimer::singleShot(0, &window, [&window, paths] { window.addFiles(paths); });
    return app.exec();
}
