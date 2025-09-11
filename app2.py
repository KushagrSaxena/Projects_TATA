from flask import Flask, render_template, request, send_file
import pyodbc
import os
import sys
from datetime import datetime
from collections import defaultdict
import configparser
import secrets
import threading
import signal
import time
import webbrowser
import multiprocessing  


def resource_path(*paths) -> str:
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, *paths)


def project_path(*paths) -> str:
    return os.path.join(os.getcwd(), *paths)


def build_server_addr(server: str, port: str | None) -> str:
    if not port or "\\" in str(server):
        return server
    return f"{server},{port}"


app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = secrets.token_hex(32)

config = configparser.ConfigParser()
external_ini = project_path("config.ini")
bundled_ini = resource_path("config.ini")
ini_to_use = external_ini if os.path.exists(external_ini) else bundled_ini
config.read(ini_to_use)
db_configs = {section: dict(config[section]) for section in config.sections()}


def get_db_connection(selected_db):
    creds = db_configs.get(selected_db)
    if not creds:
        return None
    driver = creds.get('driver', 'ODBC Driver 17 for SQL Server')
    server = build_server_addr(creds.get('host', ''), creds.get('port', ''))
    database = creds['database']
    auth = creds.get('auth', '').lower()
    if auth == 'windows':
        conn_str = (
            f"DRIVER={{{driver}}};"
            f"SERVER={server};"
            f"DATABASE={database};"
            f"Trusted_Connection=yes;"
        )
    else:
        user = creds.get('user')
        if not user:
            raise ValueError("Missing 'user' field for SQL authentication in config.ini")
        password = creds.get('password', '')
        conn_str = (
            f"DRIVER={{{driver}}};"
            f"SERVER={server};"
            f"DATABASE={database};"
            f"UID={user};"
            f"PWD={password};"
        )
    return pyodbc.connect(conn_str)


def get_grouped_configs():
    cfg = configparser.ConfigParser()
    cfg.read(ini_to_use)
    grouped = defaultdict(list)
    for section in cfg.sections():
        if ":" in section:
            group, name = section.split(":", 1)
            grouped[group].append(name)
    return grouped


def generate_report_file(report_type):
    folder = project_path("report", report_type)
    os.makedirs(folder, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    return os.path.join(folder, f"{report_type}_{timestamp}.txt")


@app.route('/', methods=['GET', 'POST'])
def index():
    grouped_configs = get_grouped_configs()
    if request.method == 'POST':
        selected_db = request.form.get('db_config')
        if not selected_db or selected_db not in db_configs:
            return "Invalid DB config selected", 400
        meter_file = request.files.get('meter_file')
        if not meter_file:
            return "Meter file is required", 400
        meter_ids = (
            meter_file.read().decode(errors='ignore').splitlines()  
            if meter_file else []
        )
        meter_ids = [m.strip() for m in meter_ids if m.strip()]
        if not meter_ids:
            return "Meter file is empty", 400
        action = request.form.get('action')
        if action not in ['generate_interval', 'generate_event', 'generate_register', 'generate_snapshot']:
            return "Invalid action type", 400
        suffix = action.split("_")[-1]
        from_dt = request.form.get(f'from_date_{suffix}', '').strip()
        to_dt = request.form.get(f'to_date_{suffix}', '').strip()
        if not from_dt or not to_dt:
            return "From and To datetime must be provided.", 400
        try:
            from_date = datetime.strptime(from_dt, "%Y-%m-%dT%H:%M")
            to_date = datetime.strptime(to_dt, "%Y-%m-%dT%H:%M")
        except ValueError:
            return "Invalid datetime format. Use YYYY-MM-DDTHH:MM", 400
        filename = generate_report_file(suffix)
        conn = get_db_connection(selected_db)
        if not conn:
            return "Database connection failed", 500
        try:
            if action == 'generate_interval':
                generate_interval_report(conn, filename, meter_ids, from_date, to_date)
            elif action == 'generate_event':
                generate_event_report(conn, filename, meter_ids, from_date, to_date)
            elif action == 'generate_register':
                generate_register_report(conn, filename, meter_ids, from_date, to_date)
            elif action == 'generate_snapshot':
                generate_snapshot_report(conn, filename, meter_ids, from_date, to_date)
        finally:
            conn.close()
        download_name = os.path.basename(filename)
        return send_file(filename, as_attachment=True, download_name=download_name)
    return render_template('index.html', grouped_configs=grouped_configs)


def generate_interval_report(conn, filename, meter_ids, from_date, to_date, max_size_mb=40):
    max_bytes = max_size_mb * 1024 * 1024
    cursor = conn.cursor()
    placeholders = ','.join(['?'] * len(meter_ids))
    query = f"""
    SELECT e.Meter_ID, '' as ALT_DEVICE_ID, i.INTERVAL_END_TIME, p.PARAM_NAME, i.PARAM_VALUE, i.FLAG
    FROM interval_data i
    JOIN Equipment e ON i.EQUIPMENT_ID = e.ID
    JOIN PARAMETER_MASTER p ON i.PARAM_ID = p.ID AND PARAM_TYPE = 'Interval'
    WHERE e.METER_ID IN ({placeholders}) AND i.INTERVAL_END_TIME BETWEEN ? AND ? 
    ORDER BY i.INTERVAL_END_TIME
    """
    cursor.execute(query, meter_ids + [from_date, to_date])
    columns = [desc[0] for desc in cursor.description]
    rows = cursor.fetchall()
    with open(filename, 'w', encoding='utf-8') as f:
        f.write("METER_NO~ALT_DEVICE_ID~END_TIME~PARAM_NAME~PARAM_VALUE~FLAGS\n")
        for row in rows:
            row = dict(zip(columns, row))
            end_time = row['INTERVAL_END_TIME']
            end_time_str = end_time.strftime('%d-%m-%Y %H:%M:%S') if isinstance(end_time, datetime) else str(end_time)
            f.write(f"{row['Meter_ID']}~{row['ALT_DEVICE_ID']}~{end_time_str}~{row['PARAM_NAME']}~{row['PARAM_VALUE']}~{row['FLAG']}\n")
            f.flush()
            if f.tell() >= max_bytes:
                break
    cursor.close()


def generate_event_report(conn, filename, meter_ids, from_date, to_date):
    cursor = conn.cursor()
    placeholders = ','.join(['?'] * len(meter_ids))
    query = f"""
        SELECT e.Meter_ID, '', RIGHT(REPLICATE('0', 3) + em.EVENT_CD, 3) AS EVENT_CD, ed.EVENT_TIME, ed.EVENT_REPORTING_TIME,
               ea.PARAM_ID, ea.PARAM_VALUE, pm.PARAM_NAME
        FROM EVENT_DATA ed
        JOIN Equipment e ON ed.EQUIPMENT_ID = e.ID
        JOIN EVENT_MASTER em ON ed.EVENT_ID = em.ID
        LEFT JOIN EVENT_ATTRIBUTE_DATA ea ON ea.EQUIPMENT_ID = ed.EQUIPMENT_ID AND ea.EVENT_ID = ed.EVENT_ID AND ea.EVENT_TIME = ed.EVENT_TIME
        LEFT JOIN PARAMETER_MASTER pm ON ea.PARAM_ID = pm.ID
        WHERE ed.EVENT_TIME BETWEEN ? AND ? AND e.METER_ID IN ({placeholders})
    """
    cursor.execute(query, [from_date, to_date] + meter_ids)
    columns = [desc[0] for desc in cursor.description]
    rows = cursor.fetchall()
    grouped = defaultdict(list)
    for row in rows:
        row = dict(zip(columns, row))
        key = (row['Meter_ID'], row['EVENT_CD'], row['EVENT_TIME'], row['EVENT_REPORTING_TIME'])
        val = f"{row['PARAM_NAME']}={row['PARAM_VALUE']}" if row['PARAM_NAME'] else ''
        grouped[key].append(val)
    with open(filename, "w", encoding='utf-8') as f:
        f.write("Meter_ID~Event_CD~Event_Time~Reporting_Time~Event_Values\n")
        for key, values in grouped.items():
            f.write(f"{key[0]}~{key[1]}~{key[2]}~{key[3]}~{', '.join(values) or 'NA'}\n")
    cursor.close()


def generate_register_report(conn, filename, meter_ids, from_date, to_date):
    cursor = conn.cursor()
    placeholders = ','.join(['?'] * len(meter_ids))
    query = f"""
    SELECT e.Meter_ID, '' AS ALT_DEVICE_ID, rd.END_TIME, rd.DEMAND_PEAK_TIME, pm.PARAM_NAME, rd.PARAM_VALUE, rd.FLAG
    FROM REGISTER_DATA rd
    JOIN PARAMETER_MASTER pm ON rd.PARAM_ID = pm.ID
    JOIN Equipment e ON rd.EQUIPMENT_ID = e.ID
    WHERE pm.PARAM_TYPE = 'Register' AND rd.END_TIME BETWEEN ? AND ? AND e.METER_ID IN ({placeholders})
    """
    cursor.execute(query, [from_date, to_date] + meter_ids)
    columns = [desc[0] for desc in cursor.description]
    rows = cursor.fetchall()
    with open(filename, "w", encoding='utf-8') as f:
        f.write("METER_NO~ALT_DEVICE_ID~DATETIME~DEMAND_PEAK_TIME~PARAM_NAME~PARAM_VALUE~FLAGS\n")
        for row in rows:
            row = dict(zip(columns, row))
            
            end_time = row['END_TIME']
            end_time_str = ''
            if end_time is not None:
                if isinstance(end_time, datetime):
                    end_time_str = end_time.strftime('%d-%m-%Y %H:%M:%S')
                else:
                    try:
                        end_time_str = datetime.fromisoformat(str(end_time)).strftime('%d-%m-%Y %H:%M:%S')
                    except Exception:
                        end_time_str = str(end_time)

            peak_time = row['DEMAND_PEAK_TIME']
            peak_time_str = ''
            if peak_time is not None and str(peak_time).upper() != 'NULL':
                if isinstance(peak_time, datetime):
                    peak_time_str = peak_time.strftime('%d-%m-%Y %H:%M:%S')
                else:
                    try:
                        peak_time_str = datetime.fromisoformat(str(peak_time)).strftime('%d-%m-%Y %H:%M:%S')
                    except Exception:
                        peak_time_str = str(peak_time)
            
            f.write(f"{row['Meter_ID']}~{row['ALT_DEVICE_ID']}~{end_time_str}~{peak_time_str}~{row['PARAM_NAME']}~{row['PARAM_VALUE']}~{row['FLAG']}\n")
    cursor.close()


def generate_snapshot_report(conn, filename, meter_ids, from_date, to_date):
    cursor = conn.cursor()
    placeholders = ','.join(['?'] * len(meter_ids))
    query = f"""
        SELECT e.Meter_ID, '' AS ALT_DEVICE_ID, RIGHT(REPLICATE('0', 3) + CAST(sd.SNAPSHOT_ID AS NVARCHAR), 3) AS SNAPSHOT_ID,
               sd.SNAPSHOT_TIME, pm.PARAM_NAME, sat.PARAM_VALUE
        FROM SNAPSHOT_DATA sd
        JOIN SNAPSHOT_ATTRIBUTE sat ON sd.SNAPSHOT_TIME = sat.SNAPSHOT_TIME AND sd.SNAPSHOT_ID = sat.SNAPSHOT_ID
        JOIN Equipment e ON sd.EQUIPMENT_ID = e.ID
        JOIN PARAMETER_MASTER pm ON sat.PARAM_ID = pm.ID
        WHERE pm.PARAM_TYPE = 'Instant' AND sd.SNAPSHOT_TIME BETWEEN ? AND ? AND e.METER_ID IN ({placeholders})
    """
    cursor.execute(query, [from_date, to_date] + meter_ids)
    columns = [desc[0] for desc in cursor.description]
    rows = cursor.fetchall()
    grouped = defaultdict(list)
    for row in rows:
        row = dict(zip(columns, row))
        key = (row['Meter_ID'], row['SNAPSHOT_ID'], row['SNAPSHOT_TIME'])
        grouped[key].append(f"{row['PARAM_NAME']}={row['PARAM_VALUE']}")
    with open(filename, "w", encoding='utf-8') as f:
        f.write("Meter_ID~Snapshot_ID~Snapshot_Time~Snapshot_Values\n")
        for key, values in grouped.items():
            f.write(f"{key[0]}~{key[1]}~{key[2]}~{', '.join(values)}\n")
    cursor.close()


@app.route('/shutdown', methods=['POST'])
def shutdown():
    func = request.environ.get('werkzeug.server.shutdown')
    threading.Thread(target=_shutdown_worker, args=(func,), daemon=True).start()
    return 'Server is shutting down...', 200


def _shutdown_worker(func):
    time.sleep(0.2)
    if func:
        func()
    else:
        os.kill(os.getpid(), signal.SIGINT)


def open_browser():
    url = "http://127.0.0.1:5000/"
    webbrowser.open_new(url)


if __name__ == "__main__":
    multiprocessing.freeze_support()   # ✅ Required for PyInstaller
    threading.Timer(1.0, open_browser).start()
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False, threaded=True)
