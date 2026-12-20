// P0 spike (RUNTIME-001 / ADR-047): load the existing QML shell from a
// minimal native Qt 6 host with stub bridges, and measure startup time,
// idle RSS, and per-screen RSS next to the PySide6 baseline. QML warnings
// are captured to native/spike-qml-issues.txt as the P4 bridge-port
// checklist.

#include <QCoreApplication>
#include <QGuiApplication>
#include <QMetaType>
#include <QObject>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickItem>
#include <QQuickPaintedItem>
#include <QQuickWindow>
#include <QElapsedTimer>
#include <QFile>
#include <QDir>
#include <QTextStream>
#include <QTimer>
#include <QVariant>

#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

#include "stubs_generated.h"

namespace {

// Minimal stand-in for the Python-implemented FrameTimeChart: same module
// ("PerfLens" 1.0) and the same imperative Slots; paint is a no-op for now.
class FrameTimeChartStub : public QQuickPaintedItem {
    Q_OBJECT
public:
    Q_PROPERTY(int plotInset READ plotInset CONSTANT)
    int plotInset() const { return 8; }
    explicit FrameTimeChartStub(QQuickItem* parent = nullptr)
        : QQuickPaintedItem(parent) {}
    Q_INVOKABLE void set_colors(const QVariantMap&) {}
    Q_INVOKABLE void set_series(const QVariantList&, const QVariantList&,
                                const QVariantList&, const QVariantList&,
                                qreal, qreal, qreal) {}
    void paint(QPainter*) override {}
};

std::vector<std::pair<QString, QString>> g_issues;

void capture_message(QtMsgType type, const QMessageLogContext&, const QString& message) {
    if (type == QtWarningMsg || type == QtCriticalMsg || type == QtFatalMsg) {
        g_issues.emplace_back(message.left(200), message.left(4));
    }
}

qint64 resident_kib() {
    std::ifstream status("/proc/self/status");
    std::string line;
    while (std::getline(status, line)) {
        if (line.rfind("VmRSS:", 0) == 0) {
            // "VmRSS:    123456 kB"
            const qint64 value = std::strtoll(line.c_str() + 6, nullptr, 10);
            return value;
        }
    }
    return 0;
}

}  // namespace

#include "main.moc"

int main(int argc, char** argv) {
    qInstallMessageHandler(capture_message);
    const bool debug = qEnvironmentVariable("SPIKE_DEBUG") == "1";
    if (debug) {
        std::printf("A:entry\n");
        std::fflush(stdout);
    }
    QGuiApplication app(argc, argv);
    // Standalone deploy: default to <exe>/qml so double-clicking the shipped
    // executable works from any working directory.
    const QString qmlDir = argc > 1
        ? QString::fromUtf8(argv[1])
        : QDir(QCoreApplication::applicationDirPath()).filePath(QStringLiteral("qml"));
    const QDir qmlDirectory(qmlDir);

    qmlRegisterType<FrameTimeChartStub>("PerfLens", 1, 0, "FrameTimeChart");
    if (debug) {
        std::printf("B:registered\n");
        std::fflush(stdout);
    }

    SpikeBridge bridge;
    SpikeResults results;
    SpikeGames games;
    SpikeCapture capture;
    SpikeHistory history;
    SpikeSettings settings;
    SpikeHotkeys hotkeys;

    QQmlApplicationEngine engine;
    auto* context = engine.rootContext();
    context->setContextProperty("bridge", &bridge);
    context->setContextProperty("results", &results);
    context->setContextProperty("games", &games);
    context->setContextProperty("capture", &capture);
    context->setContextProperty("history", &history);
    context->setContextProperty("settings", &settings);
    context->setContextProperty("hotkeys", &hotkeys);
    context->setContextProperty("uiColors", QVariantMap{});
    // Make the bundled qml/ tree (QtQuick modules + application QML) an
    // explicit import root; this is what lets the windeployqt bundle load
    // without a machine-wide Qt installation.
    engine.addImportPath(qmlDirectory.absolutePath());

    QElapsedTimer timer;
    timer.start();
    engine.load(QUrl::fromLocalFile(qmlDirectory.absoluteFilePath("PerfLens.qml")));
    const qint64 startup_ms = timer.elapsed();
    if (debug) {
        std::printf("D:loaded startup_ms=%lld\n", static_cast<long long>(startup_ms));
        std::fflush(stdout);
    }
    const bool loaded = !engine.rootObjects().isEmpty();

    // SPIKE_EXIT_EARLY=1: quit right after the shell is ready, so the whole
    // process wall time approximates "binary start -> shell ready" for the
    // startup comparison against the Python build.
    if (qEnvironmentVariable("SPIKE_EXIT_EARLY") == "1") {
        std::printf("loaded=%d startup_ms=%lld\n", loaded ? 1 : 0,
                    static_cast<long long>(startup_ms));
        return loaded ? 0 : 1;
    }

    qint64 rss_idle = 0;
    qint64 rss_results = 0;
    qint64 rss_settings = 0;

    QTimer::singleShot(600, &app, [&]() {
        rss_idle = resident_kib();
        if (loaded) {
            auto* root = engine.rootObjects().first();
            root->setProperty("screen", QStringLiteral("results"));
        }
    });
    QTimer::singleShot(1400, &app, [&]() {
        rss_results = resident_kib();
        if (loaded) {
            auto* root = engine.rootObjects().first();
            root->setProperty("screen", QStringLiteral("settings"));
        }
    });
    QTimer::singleShot(2100, &app, [&]() {
        rss_settings = resident_kib();

        QFile report("native/spike-report.json");
        if (report.open(QIODevice::WriteOnly | QIODevice::Text)) {
            QTextStream stream(&report);
            stream << "{\n";
            stream << "  \"loaded\": " << (loaded ? "true" : "false") << ",\n";
            stream << "  \"startup_ms\": " << startup_ms << ",\n";
            stream << "  \"rss_idle_kib\": " << rss_idle << ",\n";
            stream << "  \"rss_results_kib\": " << rss_results << ",\n";
            stream << "  \"rss_settings_kib\": " << rss_settings << ",\n";
            stream << "  \"qml_issue_count\": " << g_issues.size() << "\n";
            stream << "}\n";
        }
        QFile issues("native/spike-qml-issues.txt");
        if (issues.open(QIODevice::WriteOnly | QIODevice::Text)) {
            QTextStream stream(&issues);
            for (const auto& issue : g_issues) {
                stream << "[" << issue.second << "] " << issue.first << "\n";
            }
        }        std::printf("loaded=%d startup_ms=%lld rss_idle=%lld rss_results=%lld rss_settings=%lld issues=%d\n",
                    loaded ? 1 : 0,
                    static_cast<long long>(startup_ms),
                    static_cast<long long>(rss_idle),
                    static_cast<long long>(rss_results),
                    static_cast<long long>(rss_settings),
                    static_cast<int>(g_issues.size()));
        app.quit();
    });

    return app.exec();
}
