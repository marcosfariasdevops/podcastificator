#include "src/platform.h"

#include <QCoreApplication>
#include <QDir>
#include <QQuickStyle>
#include <QTimer>
#include <QVariant>

static bool has_module(const QQmlApplicationEngine& engine, const QString& module)
{
    const auto paths = engine.importPathList();
    for (const auto& path : paths) {
        const QString base = path.startsWith("qrc:/") ? path.mid(3) : path;
        if (QDir(base).exists(module + "/qmldir")) {
            return true;
        }
    }
    return false;
}

void choose_style(const QQmlApplicationEngine& engine)
{
    const auto requested = QQuickStyle::name();
    if (requested == "org.kde.union" && has_module(engine, "org/kde/union")) {
        return;
    }
    if (requested.isEmpty() || requested == "org.kde.desktop" || requested == "org.kde.union") {
        QQuickStyle::setStyle(has_module(engine, "org/kde/desktop") ? "org.kde.desktop" : "Basic");
    }
}

bool loaded(const QQmlApplicationEngine& engine)
{
    return !engine.rootObjects().isEmpty();
}

void verify_library(const QQmlApplicationEngine& engine)
{
    auto* root = engine.rootObjects().constFirst();
    auto* timer = new QTimer(root);
    QObject::connect(timer, &QTimer::timeout, root, [root, opened = false]() mutable {
        const auto state = root->property("libraryState").toString();
        if (state.isEmpty() || state == "loading") {
            return;
        }
        const auto expected = qEnvironmentVariable("PODCASTIFICATOR_SMOKE_STATE");
        const auto style = qEnvironmentVariable("PODCASTIFICATOR_SMOKE_STYLE");
        const bool ok = state == expected
            && (style.isEmpty() || style == QQuickStyle::name())
            && (state != "ready" || root->property("projectCount").toInt() == 1);
        if (ok && qEnvironmentVariableIsSet("PODCASTIFICATOR_SMOKE_EPISODE")) {
            if (!opened) {
                opened = QMetaObject::invokeMethod(root, "openFirstEpisode");
                if (!opened) {
                    QCoreApplication::exit(1);
                }
                return;
            }
            if (!root->property("episodeLoaded").toBool()) {
                return;
            }
            QVariant passed;
            if (!QMetaObject::invokeMethod(root, "verifyFirstEpisodeEdit", Q_RETURN_ARG(QVariant, passed)) || !passed.toBool()) {
                qWarning() << "Native word correction smoke failed";
                QCoreApplication::exit(1);
                return;
            }
        }
        qInfo() << "Library state:" << state << "Qt Quick Controls style:" << QQuickStyle::name();
        QCoreApplication::exit(ok ? 0 : 1);
    });
    timer->start(25);
    QTimer::singleShot(10000, root, [] { QCoreApplication::exit(1); });
}
