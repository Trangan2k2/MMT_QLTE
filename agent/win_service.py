"""Windows Service 'OGKService' (LocalSystem).

Service chạy bằng chính python.exe của môi trường ảo (không qua pythonservice.exe), nhờ vậy tìm thấy đủ thư viện.
Cài đặt: python agent/win_service.py --startup auto install   (scripts/ogk_service.ps1 gọi lệnh này)
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# SCM khởi động tệp này từ System32 nên phải tự thêm thư mục dự án, và bỏ thư mục agent/ khỏi sys.path
sys.path[0] = ROOT

import servicemanager
import win32serviceutil
import win32service

from agent.config import DEFAULT_DATA_DIR
from agent.service import AgentRunner


class OGKService(win32serviceutil.ServiceFramework):
    _svc_name_ = "OGKService"
    _svc_display_name_ = "OpenGuard Kids Agent"
    _svc_description_ = "Dịch vụ đồng hành và bảo vệ trẻ em OpenGuard Kids"
    _exe_name_ = sys.executable
    _exe_args_ = f'-u "{os.path.abspath(__file__)}"'

    def __init__(self, svc_args):
        super().__init__(svc_args)
        dns_port = 53
        self.runner = AgentRunner(
            data_dir=DEFAULT_DATA_DIR, dns_port=dns_port, manage_dns=(dns_port == 53), require_tray=True
        )

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        self.runner.stop_event.set()

    def SvcDoRun(self):
        servicemanager.LogInfoMsg("OGKService: bắt đầu")
        try:
            self.runner.run_forever()
        finally:
            self.runner.stop()
        servicemanager.LogInfoMsg("OGKService: đã dừng")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(OGKService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        win32serviceutil.HandleCommandLine(OGKService)
