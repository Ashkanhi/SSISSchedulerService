# SSISService.py
# این فایل یک اسکریپت پایتون است که می‌تواند:
# - به صورت دستی برای تست اجرا شود
# - به عنوان یک سرویس ویندوز نصب و اجرا شود
# - پکیج‌های SSIS را بر اساس زمان‌بندی اجرا کند

# --- وارد کردن کتابخانه‌های مورد نیاز ---
import os                 # برای کار با مسیر فایل‌ها
import sys                # برای دسترسی به آرگومان‌های خط فرمان
import time               # برای ایجاد تأخیر (sleep)
import logging            # برای ثبت لاگ (log)
import configparser       # برای خواندن فایل Config.ini
import pyodbc             # برای اتصال به SQL Server
import schedule           # برای زمان‌بندی (مثلاً هر دقیقه یک‌بار)
from datetime import datetime  # برای نمایش زمان در لاگ
from threading import Thread   # برای اجرای زمان‌بندی در پس‌زمینه

# کتابخانه‌های مربوط به سرویس ویندوز
import win32serviceutil
import win32service
import win32event
import servicemanager
import socket

 

def get_base_dir():
    if getattr(sys, 'frozen', False):
        # اجرا به عنوان exe (pyinstaller)
        return os.path.dirname(sys.executable)
    else:
        # اجرا به عنوان اسکریپت پایتون
        return os.path.dirname(os.path.abspath(__file__))

BASE_DIR = get_base_dir()
CONFIG_FILE = os.path.join(BASE_DIR, "Config.ini")
LOG_FILE = os.path.join(BASE_DIR, "ssis_sql_log.txt")

# --- تنظیم سیستم لاگ‌گیری ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8'),
        logging.StreamHandler()  # برای دیباگ در ترمینال
    ]
)

# ==============================
# تابع اجرای پکیج SSIS
# ==============================
def run_ssis_package_via_sql(
    server,
    database,
    folder_name,
    project_name,
    package_name,
    logging_level=1,
    username=None,
    password=None
):
    """
    این تابع یک پکیج SSIS را در SQL Server اجرا می‌کند.
    ورودی‌ها: اطلاعات اتصال و نام فولدر/پروژه/پکیج
    خروجی: True اگر موفق بود، False اگر خطا داد
    """
    if username and password:
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={server};DATABASE={database};"
            f"UID={username};PWD={password}"
        )
    else:
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={server};DATABASE={database};"
            f"Trusted_Connection=yes"
        )

    conn = None
    try:
        conn = pyodbc.connect(conn_str)
        cursor = conn.cursor()
        logging.info("✅ Connected to SQL Server.")

        cursor.execute("""
            DECLARE @execution_id BIGINT;
            EXEC [SSISDB].[catalog].[create_execution]
                @package_name = ?,
                @project_name = ?,
                @folder_name = ?,
                @use32bitruntime = 0,
                @reference_id = NULL,
                @execution_id = @execution_id OUTPUT;
            SELECT @execution_id;
        """, (package_name, project_name, folder_name))

        execution_id = cursor.fetchone()[0]
        logging.info(f"📦 Execution ID: {execution_id}")

        cursor.execute("""
            EXEC [SSISDB].[catalog].[set_execution_parameter_value]
                @execution_id = ?,
                @object_type = 50,
                @parameter_name = N'LOGGING_LEVEL',
                @parameter_value = ?
        """, (execution_id, logging_level))
        logging.info(f"📝 Logging level set to {logging_level}")

        cursor.execute("EXEC [SSISDB].[catalog].[start_execution] @execution_id = ?", execution_id)
        conn.commit()
        logging.info(f"🚀 Package '{package_name}' started.")

        while True:
            cursor.execute("SELECT [status] FROM [SSISDB].[catalog].[executions] WHERE execution_id = ?", execution_id)
            row = cursor.fetchone()
            if not row:
                logging.error("❌ Execution record not found.")
                return False

            status = row[0]
            if status == 4:
                logging.error("❌ Package execution failed.")
                return False
            elif status in (8, 9):
                logging.info("✅ Package completed successfully.")
                return True
            else:
                logging.info(f"⏳ Status: {status} — waiting...")
                time.sleep(10)

    except Exception as e:
        logging.error(f"💥 Execution error: {e}")
        return False
    finally:
        if conn:
            conn.close()
            logging.info("🔌 Connection closed.")

# ==============================
# تابع کار زمان‌بندی شده
# ==============================
def job():
    """
    این تابع هر بار که زمان‌بندی فرا می‌رسد، اجرا می‌شود.
    تنظیمات را از Config.ini می‌خواند و پکیج را اجرا می‌کند.
    """
    logging.info("=== 🕒 Starting scheduled job ===")
    
    if not os.path.exists(CONFIG_FILE):
        logging.error(f"❌ Config file missing: {CONFIG_FILE}")
        return

    try:
        config = configparser.ConfigParser()
        config.read(CONFIG_FILE, encoding='utf-8')

        SERVER = config['DATABASE']['SERVER']
        DATABASE = config['DATABASE']['DATABASE']
        FOLDER_NAME = config['SSIS_PACKAGE']['FOLDER_NAME']
        PROJECT_NAME = config['SSIS_PACKAGE']['PROJECT_NAME']
        PACKAGE_NAME = config['SSIS_PACKAGE']['PACKAGE_NAME']
        USERNAME = config['AUTHENTICATION']['USERNAME'] or None
        PASSWORD = config['AUTHENTICATION']['PASSWORD'] or None
        LOG_LEVEL = int(config['LOGGING'].get('LEVEL', 1))

        success = run_ssis_package_via_sql(
            server=SERVER,
            database=DATABASE,
            folder_name=FOLDER_NAME,
            project_name=PROJECT_NAME,
            package_name=PACKAGE_NAME,
            logging_level=LOG_LEVEL,
            username=USERNAME,
            password=PASSWORD
        )

        if success:
            logging.info("🎉 Job succeeded.")
        else:
            logging.error("💥 Job failed.")

    except Exception as e:
        logging.error(f"🚨 Job crashed: {e}")

    logging.info("=== 🎯 Job finished ===")

# ==============================
# حلقه زمان‌بندی
# ==============================
# ==============================
# حلقه زمان‌بندی (پشتیبانی از هر X دقیقه یا ساعت مشخص)
# ==============================
def scheduler_loop():
    """
    این تابع زمان‌بندی را از Config.ini می‌خواند و تنظیم می‌کند.
    پشتیبانی از:
      - every_X_minutes  (مثلاً every_5_minutes)
      - HH:MM            (مثلاً 14:30)
    """
    if not os.path.exists(CONFIG_FILE):
        logging.critical("❌ Config.ini not found at startup!")
        return

    config = configparser.ConfigParser()
    config.read(CONFIG_FILE, encoding='utf-8')
    run_at = config['SCHEDULE']['RUN_AT'].strip()

    try:
        if run_at.lower().startswith("every_") and run_at.endswith("_minutes"):
            # مثال: every_5_minutes
            minutes = int(run_at.split("_")[1])
            schedule.every(minutes).minutes.do(job)
            logging.info(f"⏱️ Scheduled: every {minutes} minutes")
        elif ":" in run_at:
            # مثال: 14:30
            schedule.every().day.at(run_at).do(job)
            logging.info(f"⏰ Scheduled: daily at {run_at}")
        else:
            # پیش‌فرض: هر 4 ساعت (240 دقیقه)
            schedule.every(240).minutes.do(job)
            logging.info("⏱️ Scheduled: every 4 hours (default)")
    except Exception as e:
        logging.error(f"🚨 Invalid RUN_AT format in Config.ini: {e}")
        logging.info("⏱️ Falling back to every minute.")
        schedule.every().minute.do(job)

    # حلقه اصلی
    while True:
        schedule.run_pending()
        time.sleep(30)

# ==============================
# کلاس سرویس ویندوز (اصلاح‌شده و کامل)
# ==============================
class SSISSchedulerService(win32serviceutil.ServiceFramework):
    # ویژگی‌های ضروری برای هر سرویس ویندوز
    _svc_name_ = "SSISSchedulerService"               # نام داخلی (بدون فاصله)
    _svc_display_name_ = "SSIS Package Scheduler"     # نام نمایشی در services.msc
    _svc_description_ = "Runs SSIS packages on schedule using Python."

    def __init__(self, args):
        win32serviceutil.ServiceFramework.__init__(self, args)
        self.hWaitStop = win32event.CreateEvent(None, 0, 0, None)
        socket.setdefaulttimeout(60)

    def SvcStop(self):
        # گزارش توقف سرویس به ویندوز
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        win32event.SetEvent(self.hWaitStop)

    def SvcDoRun(self):
        # ثبت شروع سرویس در Event Log ویندوز
        servicemanager.LogMsg(
            servicemanager.EVENTLOG_INFORMATION_TYPE,
            servicemanager.PYS_SERVICE_STARTED,
            (self._svc_name_, '')
        )
        logging.info("✅ Windows Service started.")
        # اجرای زمان‌بندی در یک thread جداگانه
        t = Thread(target=scheduler_loop, daemon=True)
        t.start()
        # منتظر بمان تا سرویس stop شود
        win32event.WaitForSingleObject(self.hWaitStop, win32event.INFINITE)
        logging.info("🛑 Windows Service stopped.")

# ==============================
# نقطه ورود اصلی برنامه
# ==============================
if __name__ == '__main__':
    if len(sys.argv) == 1:
        # اجرا به عنوان سرویس (توسط Service Control Manager)
        try:
            servicemanager.Initialize()
            servicemanager.PrepareToHostSingle(SSISSchedulerService)
            servicemanager.StartServiceCtrlDispatcher()
        except Exception as e:
            logging.error(f"❌ Service startup failed: {e}")
    else:
        # اجرا از خط فرمان (نصب/حذف/تست)
        if any(cmd in sys.argv for cmd in ["install", "remove", "start", "stop"]):
            win32serviceutil.HandleCommandLine(SSISSchedulerService)
        elif "test" in sys.argv:
            logging.info("🧪 Manual test mode (single run)")
            job()
        else:
            logging.info("🔁 Console scheduler mode")
            scheduler_loop()