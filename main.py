from PyQt5.QtCore import Qt, QTimer, QRectF
from PyQt5.QtGui import QPainter, QPen, QFont, QColor
from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QLabel
import requests
import subprocess
import webbrowser
import pandas as pd
import encodings.idna
import traceback
from gui import Ui_MainWindow
from PyQt5.QtCore import Qt, pyqtSignal, QObject
from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtWidgets import QFileDialog, QTableWidgetItem, QMessageBox, QButtonGroup
import sys
import os
import atexit
import signal
from time import sleep
from threading import Lock, Thread
import json
from compat_ui import alert, password, confirm
from runtime_paths import open_sheets_folder as open_runtime_sheets_folder
import datetime
import ai_client
import ai_notice
global app
global GUI
global mainWindow
print('App started....')


class StatusModel(QtCore.QAbstractListModel):

    def __init__(self, *args, status=None, **kwargs):
        super(StatusModel, self).__init__(*args, **kwargs)
        self.status = status or []

    def data(self, index, role):
        if role == Qt.DisplayRole:
            _, text = self.status[index.row()]
            return text
        if role == Qt.ForegroundRole:
            return QColor('#555')
        if role == Qt.FontRole:
            font = QFont('Arial')
            return font
        if role == Qt.TextAlignmentRole:
            return Qt.AlignCenter
        if role == Qt.BackgroundRole:
            _status, _ = self.status[index.row()]
            if _status:
                return QColor('#DCE3ED')

    def rowCount(self, index):
        return len(self.status)


class MyGui(Ui_MainWindow, QtWidgets.QWidget):

    def __init__(self, mainWindow):
        Ui_MainWindow.__init__(self)
        QtWidgets.QWidget.__init__(self)
        self.setupUi(mainWindow)


class Report(QObject):
    s = pyqtSignal(str, int)
    ai_warning = pyqtSignal(str)
    status = pyqtSignal(str)
    progress = pyqtSignal(int, float, str)
    session_ended = pyqtSignal()


class Main:

    def __init__(self):
        self.sub_exp = 0
        self.try_failed = 0
        self.logger = var.logging
        self.logger.getLogger('requests').setLevel(var.logging.WARNING)
        GUI.lineEdit_subject.setText(var.compose_email_subject)
        GUI.textBrowser_body.setText(var.compose_email_body)
        GUI.signal = Report()
        GUI.signal.s.connect(self.update_report)
        GUI.signal.ai_warning.connect(self.show_ai_warning)
        GUI.signal.status.connect(GUI.label_status.setText)
        GUI.signal.progress.connect(self.show_progress)
        GUI.signal.session_ended.connect(self.session_ended)
        GUI.model = StatusModel()
        GUI.statusView.setModel(GUI.model)
        for index in range(1, 8):
            GUI.model.status.append((False, 'Phase {}'.format(index)))
        GUI.model.layoutChanged.emit()
        GUI.cancelButton.setEnabled(False)
        GUI.cancelButton.clicked.connect(self.cancel)
        GUI.startButton.clicked.connect(self.start)
        GUI.pushButton_update_config.clicked.connect(self.update)
        GUI.pushButton_open_sheets_folder.clicked.connect(
            self.open_sheets_folder)
        layout = QVBoxLayout()
        GUI.progress_bar = CircularProgress(phase=0)
        GUI.progress_bar.setObjectName('progress_bar')
        layout.addWidget(GUI.progress_bar)
        layout.setAlignment(Qt.AlignCenter)
        GUI.progress_bar_widget.setLayout(layout)
        self.time_interval_sub_check = 3600
        Thread(target=self.check_for_subscription, daemon=True).start()
        self.mode_button_group = QButtonGroup()
        self.mode_button_group.setExclusive(True)
        self.mode_button_group.addButton(GUI.pushButton_canned_mode)
        self.mode_button_group.addButton(GUI.pushButton_ai_mode)
        GUI.pushButton_canned_mode.clicked.connect(
            lambda: self.set_compose_mode(False))
        GUI.pushButton_ai_mode.clicked.connect(
            lambda: self.set_compose_mode(True))
        GUI.stackedWidget.currentChanged.connect(self.handle_stack_change)
        self.ai_mode_enabled = None
        self.handle_stack_change(GUI.stackedWidget.currentIndex())
        self.set_compose_mode(False)

    def _thread_notice(self, message, should_close=False):
        print(message)
        try:
            GUI.label_status.setText(message)
        except Exception:
            pass
        if should_close:
            try:
                QtCore.QTimer.singleShot(0, mainWindow.close)
            except Exception:
                pass

    def check_for_subscription(self):
        while True:
            try:
                url = var.api + \
                    'verify/check_for_subscription/{}'.format(var.login_email)
                response = requests.post(url, timeout=10)
                data = response.json()
                if response.status_code == 200:
                    if data['status'] == 2:
                        self.try_failed = 0
                        print(data['end_date'])
                        date = str(data['end_date'])
                        self._thread_notice(
                            'Subscription Expired at {}. Software will exit soon.'.format(
                                date),
                            should_close=True
                        )
                    elif data['status'] == 3:
                        self.try_failed = 0
                        print('sub deactivated')
                        self._thread_notice(
                            'Subscription deactivated. Software will exit soon.',
                            should_close=True
                        )
                    elif data['status'] == 1:
                        self.try_failed = 0
                        print(data['days_left'])
                        if 'Phase' not in GUI.label_status.text():
                            GUI.label_status.setText(
                                'Subscription ends after {} days.'.format(data['days_left']))
                    else:
                        self.try_failed = 0
                        self._thread_notice(
                            'Account not found', should_close=True)
                else:
                    self._thread_notice('Error on server. Contact Admin.')
            except Exception as e:
                self.try_failed += 1
                print('error at check_for_subscription: {}'.format(
                    traceback.format_exc()))
                GUI.label_status.setText('Check your internet connection.')
                if self.try_failed > 3:
                    self._thread_notice(
                        'Check your internet connection.', should_close=True)
            sleep(self.time_interval_sub_check)

    def update(self):
        var.compose_email_subject = GUI.lineEdit_subject.text().strip()
        var.compose_email_body = GUI.textBrowser_body.toPlainText().strip()
        Thread(target=var.compose_saving, daemon=True).start()

    def open_sheets_folder(self):
        try:
            open_runtime_sheets_folder(
                var.RUNTIME_PATHS.data_dir,
                lambda sheets_dir: QtGui.QDesktopServices.openUrl(
                    QtCore.QUrl.fromLocalFile(str(sheets_dir))
                ),
            )
        except OSError as error:
            self.logger.error("Could not open sheets folder: %s", error)
            alert(
                text="Could not open the sheets folder.",
                title="Sheets folder",
                button="OK",
            )

    def update_report(self, text, flag):
        if flag:
            text = '<span style=" color: #96bb7c;">%s</span>' % text
        else:
            text = '<span style=" color: #ee9595;">%s</span>' % text
        GUI.textBrowser_report.append(text)

    def show_ai_warning(self, message):
        # Runs on the UI thread (queued signal). Non-modal so sending continues.
        GUI.label_status.setText('AI not working - sending canned messages')
        self.update_report(message.replace('\n\n', ' '), False)
        box = QMessageBox(mainWindow)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle('AI mode not working')
        box.setText(message)
        box.setStandardButtons(QMessageBox.Ok)
        box.setModal(False)
        box.setAttribute(Qt.WA_DeleteOnClose)
        box.show()

    def show_progress(self, phase, progress, status):
        GUI.progress_bar.phase = phase
        GUI.progress_bar.label_status = status
        GUI.progress_bar.update_progress(progress)

    def session_ended(self):
        GUI.startButton.setEnabled(True)
        GUI.cancelButton.setEnabled(False)

    def start(self):
        var.cancel = False
        ai_notice.reset()
        ai_client.reset()
        var.cache_choice_made = False
        var.resume_cached_run = False
        var.load_cache()
        if var.has_cache:
            result = confirm(
                text='Do you want to continue previous(Phase {}) run?'.format(
                    var.phase_completed),
                title='Confirmation Window',
                buttons=['Yes', 'No']
            )
            var.cache_choice_made = True
            if result == 'No':
                var.has_cache = False
                var.resume_cached_run = False
            else:
                var.resume_cached_run = True
        var.compose_email_subject = GUI.lineEdit_subject.text()
        var.compose_email_body = GUI.textBrowser_body.toPlainText()
        Thread(target=smtp.main, daemon=True).start()
        GUI.startButton.setEnabled(False)
        GUI.cancelButton.setEnabled(True)

    def cancel(self):
        # smtp.main cleans up and re-enables Start once every sender stopped;
        # starting earlier would revive the old run next to the new one.
        var.cancel = True
        GUI.cancelButton.setEnabled(False)
        GUI.label_status.setText('Stopping...')

    def handle_stack_change(self, index):
        GUI.widget_compose_mode.setVisible(index == 1)

    def set_compose_mode(self, enable_ai_mode):
        if self.ai_mode_enabled == enable_ai_mode:
            return
        self.ai_mode_enabled = enable_ai_mode
        GUI.pushButton_ai_mode.blockSignals(True)
        GUI.pushButton_canned_mode.blockSignals(True)
        GUI.pushButton_ai_mode.setChecked(enable_ai_mode)
        GUI.pushButton_canned_mode.setChecked(not enable_ai_mode)
        GUI.pushButton_ai_mode.blockSignals(False)
        GUI.pushButton_canned_mode.blockSignals(False)
        GUI.lineEdit_subject.setReadOnly(enable_ai_mode)
        GUI.textBrowser_body.setReadOnly(enable_ai_mode)
        flags = Qt.TextBrowserInteraction | Qt.LinksAccessibleByKeyboard | Qt.LinksAccessibleByMouse | Qt.TextSelectableByMouse
        if not enable_ai_mode:
            flags |= Qt.TextEditable
        GUI.textBrowser_body.setTextInteractionFlags(flags)
        if enable_ai_mode:
            GUI.lineEdit_subject.setStyleSheet('color: #9AA0A6;')
            GUI.textBrowser_body.setStyleSheet('color: #9AA0A6;')
        else:
            GUI.lineEdit_subject.setStyleSheet('')
            GUI.textBrowser_body.setStyleSheet('')
        var.email_mode = 'ai' if enable_ai_mode else 'canned'

    # def smtp(self):
    #     print(len(var.group))
    #     if len(var.group)>=20:
    #         for key, item in var.settings.items():
    #             print("Phase {} starting...".format(key))
    #             GUI.label_status.setText("Phase {} starting...".format(key))
    #             row = int(key)-1
    #             status, text = GUI.model.status[row]
    #             GUI.model.status[row] = (True, text)
    #             # GUI.model.dataChanged.emit()
    #             sleep(5)
    #     else:
    #         GUI.startButton.setEnabled(True)
    #         GUI.cancelButton.setEnabled(False)
    #         alert(text="Database should contain at least 20 emails", title="Alert", button="OK")


class CircularProgress(QWidget):

    def __init__(self, phase=1):
        super().__init__()
        self.progress = 0
        self.max_value = 100
        self.phase = phase
        self.setMinimumSize(300, 300)
        self.label_status = ''

    def update_progress(self, progress):
        """Increase progress and repaint."""
        self.progress = progress
        if self.progress > self.max_value:
            self.progress = self.max_value
        self.update()

    def paintEvent(self, event):
        """Draw circular progress with labels."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(10, 10, 250, 250)
        pen = QPen(Qt.lightGray, 10)
        painter.setPen(pen)
        painter.drawArc(rect, 0, 5760)
        pen.setColor(QColor('#3366FF'))
        painter.setPen(pen)
        angle = int(self.progress / self.max_value * 360 * 16)
        painter.drawArc(rect, 1440, -angle)
        painter.setPen(QColor('#545454'))
        painter.setFont(QFont('Arial', 30))
        painter.drawText(rect.adjusted(0, -150, 0, 0), Qt.AlignCenter, 'Phase')
        painter.setFont(QFont('Arial', 70))
        painter.drawText(rect, Qt.AlignCenter, str(self.phase))
        painter.setFont(QFont('Arial', 15))
        painter.drawText(rect.adjusted(0, 150, 0, 0),
                         Qt.AlignCenter, self.label_status)
        painter.end()


def set_icon(obj):
    try:

        def resource_path(relative_path):
            if hasattr(sys, '_MEIPASS'):
                return os.path.join(sys._MEIPASS, relative_path)
            return os.path.join(os.path.abspath('.'), relative_path)
        p = resource_path('icons/icon.ico')
        obj.setWindowIcon(QtGui.QIcon(p))
    except Exception as e:
        print(e)


if __name__ == '__main__':
    print('ran from here')
else:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    mainWindow = QtWidgets.QMainWindow()
    set_icon(mainWindow)
    mainWindow.setWindowFlags(mainWindow.windowFlags(
    ) | QtCore.Qt.WindowMinimizeButtonHint | QtCore.Qt.WindowSystemMenuHint)
    GUI = MyGui(mainWindow)
    # mainWindow.showMaximized()
    mainWindow.show()
    import var
    import smtp
    import server_client

    _cleanup_lock = Lock()
    _cleanup_done = False

    def _safe_quit_cleanup(source='quit'):
        global _cleanup_done
        with _cleanup_lock:
            if _cleanup_done:
                return
            _cleanup_done = True
        try:
            var.cancel = True
        except Exception:
            pass
        try:
            import async_reply
            async_reply.stop_async_replies()
        except Exception as exc:
            print('Safe quit async cleanup warning: {}'.format(exc))
        try:
            result = server_client.stop_heartbeat(deregister=True)
            if isinstance(result, dict) and 'error' in result:
                print('Safe quit deregister warning: {}'.format(
                    result.get('error')))
            else:
                print(
                    'Safe quit cleanup complete from {} (heartbeat stopped, deregister attempted).'.format(source))
        except Exception as exc:
            print('Safe quit cleanup failed: {}'.format(exc))

    app.aboutToQuit.connect(_safe_quit_cleanup)
    atexit.register(_safe_quit_cleanup, 'atexit')

    def _signal_cleanup(signum, _frame):
        _safe_quit_cleanup('signal {}'.format(signum))
        raise SystemExit(0)

    for _sig in (getattr(signal, 'SIGINT', None), getattr(signal, 'SIGTERM', None)):
        if _sig is None:
            continue
        try:
            signal.signal(_sig, _signal_cleanup)
        except (OSError, ValueError):
            pass
    try:
        print(len(var.group))
    except:
        Thread(target=var.load_db, daemon=True, args=('dialog',)).start()
    myMC = Main()
    sys.exit(app.exec_())
