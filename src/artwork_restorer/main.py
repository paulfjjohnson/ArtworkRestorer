"""Desktop application entry point."""
import sys
from PySide6.QtWidgets import QApplication
from artwork_restorer.gui import MainWindow


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow(); window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
