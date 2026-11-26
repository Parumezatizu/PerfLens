"""Archived pocket-history page test (the B shell has no history tab)."""

def test_pocket_history_page_lists_and_compares(qt_app) -> None:
    from PySide6.QtCore import QObject, QPointF, Qt
    from PySide6.QtTest import QTest

    from perflens.qml_app import PerfLensBridge, _create_engine
    from perflens.qml_bridge import ResultsBridge
    from perflens.qml_games import GamesBridge
    from perflens.qml_history import HistoryBridge

    history = HistoryBridge(
        object(),
        browser_loader=lambda: ((_item("r1", "Game A"), _item("r2", "Game B")), 0),
        opener=lambda run_id: None,
        comparator=lambda ids: _comparison(),
    )
    bridge, results = PerfLensBridge(), ResultsBridge()
    games = GamesBridge(read=lambda: [])
    engine = _create_engine(bridge, results, games, pocket=True, history=history)
    try:
        root = engine.rootObjects()[0]
        bridge.qobject.show("history")
        history.qobject.refresh()
        assert _pump(qt_app, lambda: history.qobject.property("count") == 2)

        page = root.findChild(QObject, "historyPage")
        assert page is not None
        mode = root.findChild(QObject, "historyModeCompare")
        assert mode is not None
        point = mode.mapToScene(QPointF(mode.width() / 2, mode.height() / 2)).toPoint()
        QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point)
        qt_app.processEvents()
        assert page.property("compareMode") is True

        history.qobject.toggle(0)
        history.qobject.toggle(1)
        qt_app.processEvents()
        compare = root.findChild(QObject, "historyCompareButton")
        assert compare is not None and compare.property("enabled") is True
        # The button sits below the fold on short screens; drive the bridge
        # action after asserting the button appeared and is enabled.
        history.qobject.compare()
        assert _pump(qt_app, lambda: history.qobject.property("comparisonVisible") is True)
    finally:
        history.wait_for_work()
        games.wait_for_scan()
        results.wait_for_load()
        del engine
