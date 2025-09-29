# 📚 ماژول‌های مورد نیاز
import pyodbc           # برای اتصال به SQL Server
import logging          # برای ثبت لاگ
import schedule         # برای زمان‌بندی
import time             # برای ایجاد تأخیر
from datetime import datetime  # برای نمایش زمان در لاگ
import configparser     # برای خواندن فایل config.ini
import os               # برای چک کردن وجود فایل

# ⚙️ تنظیم لاگ‌گیری — خروجی‌ها لاتین — توضیحات فارسی
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("ssis_sql_log.txt", encoding='utf-8'),
        logging.StreamHandler()
    ]
)

# 📖 بخش خواندن تنظیمات از config.ini
CONFIG_FILE = "Config.ini"

# چک کن فایل وجود دارد
if not os.path.exists(CONFIG_FILE):
    logging.error(f"❌ Config file '{CONFIG_FILE}' not found!")
    exit(1)

# بخوان فایل
config = configparser.ConfigParser()
config.read(CONFIG_FILE, encoding='utf-8')

# 🔧 استخراج مقادیر — با توضیحات فارسی برای شما
try:
    # 🖥️ اطلاعات اتصال به دیتابیس
    SERVER = config['DATABASE']['SERVER']        # آدرس سرور SQL
    DATABASE = config['DATABASE']['DATABASE']    # نام دیتابیس (معمولاً SSISDB)

    # 📦 اطلاعات پکیج SSIS
    FOLDER_NAME = config['SSIS_PACKAGE']['FOLDER_NAME']    # نام فولدر در SSISDB
    PROJECT_NAME = config['SSIS_PACKAGE']['PROJECT_NAME']  # نام پروژه
    PACKAGE_NAME = config['SSIS_PACKAGE']['PACKAGE_NAME']  # نام پکیج

    # 🔐 احراز هویت (اگر از SQL Auth استفاده می‌کنید)
    USERNAME = config['AUTHENTICATION']['USERNAME'] or None
    PASSWORD = config['AUTHENTICATION']['PASSWORD'] or None

    # ⏰ زمان‌بندی
    SCHEDULE_TIME = config['SCHEDULE']['RUN_AT']  # زمان اجرا یا "every_minute"

except KeyError as e:
    logging.error(f"❌ Missing config key: {e}")
    exit(1)

# 🧩 تابع اجرای پکیج SSIS از طریق SQL Server
def run_ssis_package_via_sql(
    server,
    database,
    folder_name,
    project_name,
    package_name,
    use_32bit_runtime=False,
    logging_level=1,
    username=None,
    password=None
):
    """
    اجرای پکیج SSIS از طریق فراخوانی stored procedure در SSISDB
    """
    # 🧭 ساخت رشته اتصال
    if username and password:
        conn_str = f"DRIVER={{ODBC Driver 17 for SQL Server}};SERVER={server};DATABASE={database};UID={username};PWD={password}"
    else:
        conn_str = f"DRIVER={{ODBC Driver 17 for SQL Server}};SERVER={server};DATABASE={database};Trusted_Connection=yes"

    try:
        # 🔌 برقراری اتصال
        conn = pyodbc.connect(conn_str)
        cursor = conn.cursor()
        logging.info("✅ Connected to SQL Server.")

        # 📦 ایجاد Execution
        create_exec_sql = """
        DECLARE @execution_id BIGINT;
        EXEC [SSISDB].[catalog].[create_execution]
            @package_name = ?,
            @project_name = ?,
            @folder_name = ?,
            @use32bitruntime = ?,
            @reference_id = NULL,
            @execution_id = @execution_id OUTPUT;
        SELECT @execution_id AS execution_id;
        """
        cursor.execute(create_exec_sql, (package_name, project_name, folder_name, int(use_32bit_runtime)))
        execution_id = cursor.fetchone()[0]
        logging.info(f"📦 Execution ID created: {execution_id}")

        # 📊 تنظیم سطح لاگ
        if logging_level is not None:
            set_log_sql = """
            EXEC [SSISDB].[catalog].[set_execution_parameter_value]
                @execution_id = ?,
                @object_type = 50,
                @parameter_name = N'LOGGING_LEVEL',
                @parameter_value = ?
            """
            cursor.execute(set_log_sql, (execution_id, logging_level))
            logging.info(f"📝 Logging level set to: {logging_level}")

        # ▶️ شروع اجرا
        start_exec_sql = "EXEC [SSISDB].[catalog].[start_execution] @execution_id = ?"
        cursor.execute(start_exec_sql, (execution_id,))
        conn.commit()
        logging.info(f"🚀 Package '{package_name}' started with Execution ID {execution_id}.")

        # 🔍 چک وضعیت
        check_status_sql = "SELECT [status] FROM [SSISDB].[catalog].[executions] WHERE execution_id = ?"
        while True:
            cursor.execute(check_status_sql, (execution_id,))
            status = cursor.fetchone()[0]

            if status == 4:  # failed
                logging.error(f"❌ Package failed. Status Code: {status}")
                return False
            elif status in (8, 9):  # succeeded
                logging.info("✅ Package completed successfully.")
                return True
            elif status == 2:  # running
                logging.info("⏳ Package is running...")
                time.sleep(10)
            else:
                logging.info(f"ℹ️ Package status: {status}")
                time.sleep(5)

    except Exception as e:
        logging.error(f"❌ Error executing package: {str(e)}")
        return False
    finally:
        if 'conn' in locals() and conn:
            conn.close()
            logging.info("🔌 SQL Server connection closed.")

# ⏰ تابع زمان‌بندی شده — حالا از تنظیمات config.ini استفاده می‌کنه
def job():
    logging.info("=== 🕒 Starting scheduled execution ===")

    # 🔁 اجرای پکیج با تنظیمات خوانده شده از config.ini
    success = run_ssis_package_via_sql(
        server=SERVER,
        database=DATABASE,
        folder_name=FOLDER_NAME,
        project_name=PROJECT_NAME,
        package_name=PACKAGE_NAME,
        username=USERNAME,
        password=PASSWORD
    )

    if success:
        logging.info("🎉 Package executed successfully.")
    else:
        logging.error("💥 Package execution failed.")

    logging.info("=== 🎯 Scheduled execution finished ===")

# 📆 تنظیم زمان‌بندی بر اساس config.ini
if SCHEDULE_TIME == "every_minute":
    schedule.every(1).minutes.do(job)
    print("⏱️ Running every 1 minute for testing.")
else:
    schedule.every().day.at(SCHEDULE_TIME).do(job)
    print(f"⏰ Scheduled to run daily at {SCHEDULE_TIME}.")

print("✅ SSIS Scheduler is ready. Waiting for first job...")

# 🔁 حلقه اصلی — هر 30 ثانیه چک کن
while True:
    schedule.run_pending()
    time.sleep(30)