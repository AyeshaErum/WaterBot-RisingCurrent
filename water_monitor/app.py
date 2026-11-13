from datetime import datetime
import sqlite3
import threading
import time
from flask import Flask, jsonify, render_template, request
import requests

app = Flask(__name__)
DB_NAME = "water_data.db"
ESP32_URL = "http://waterbot.local/data"  # Or use the ESP32's direct IP if mDNS fails


def init_db():
    """Initializes the SQLite database table."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ph REAL,
            turbidity_ntu REAL,
            tds_mgL REAL,
            water_level_cm REAL,
            temp_c REAL,
            uptime_s INTEGER,
            timestamp TEXT
        )
    """)
    conn.commit()
    conn.close()


def background_data_collector():
    """Periodically pulls JSON from ESP32 and saves it into SQLite database."""
    while True:
        try:
            response = requests.get(ESP32_URL, timeout=3)
            if response.status_code == 200:
                data = response.json()
                print(f"📥 Pulled from ESP32: {data}")

                # Extract values from the JSON dictionary
                ph = data.get("ph")
                turbidity_ntu = data.get("turbidity_ntu")
                tds_mgL = data.get("tds_mgL")
                water_level_cm = data.get("water_level_cm")
                temp_c = data.get("temp_c")
                uptime_s = data.get("uptime_s")
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                # Save into SQLite database
                conn = sqlite3.connect(DB_NAME)
                cursor = conn.cursor()
                cursor.execute(
                    """
                        INSERT INTO readings (ph, turbidity_ntu, tds_mgL, water_level_cm, temp_c, uptime_s, timestamp)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ph,
                        turbidity_ntu,
                        tds_mgL,
                        water_level_cm,
                        temp_c,
                        uptime_s,
                        timestamp,
                    ),
                )
                conn.commit()
                conn.close()
                print("✅ Successfully saved reading to database!")

            else:
                print(f"⚠️ ESP32 returned status code: {response.status_code}")
        except Exception as e:
            print(f"❌ Error fetching or saving data: {e}")

        time.sleep(5)  # Collect every 5 seconds


@app.route("/")
def dashboard():
    return render_template("index.html")


@app.route("/api/history", methods=["GET"])
def get_history():
    """Sends recent readings back to your frontend dashboard."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM readings ORDER BY id DESC LIMIT 50")
    rows = cursor.fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])


if __name__ == "__main__":
    init_db()
    # Start the background polling thread
    t = threading.Thread(target=background_data_collector, daemon=True)
    t.start()

    # Run Flask dashboard web server
    app.run(host="0.0.0.0", port=5000, debug=False)