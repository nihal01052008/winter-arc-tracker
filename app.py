from flask import Flask, render_template, request, redirect, jsonify, flash
import sqlite3
import json
from datetime import date, datetime, timedelta

app = Flask(__name__)
app.secret_key = "winter_arc_tracker_secret_key_2026"


# =========================
# DATABASE HELPERS & MIGRATION
# =========================

def get_db():
    conn = sqlite3.connect("database.db")
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()

    # 1. Goals Table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS goals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT,
            time TEXT,
            goal TEXT,
            day TEXT,
            difficulty TEXT DEFAULT 'Medium'
        )
    """)

    # 2. Tasks Table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            category TEXT,
            details TEXT,
            time TEXT DEFAULT 'Morning',
            completed INTEGER DEFAULT 0,
            task_date TEXT,
            xp INTEGER DEFAULT 20,
            difficulty TEXT DEFAULT 'Medium',
            goal_id INTEGER
        )
    """)

    # 3. Settings Table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)

    # 4. User Stats Table (XP, Level, Streaks)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS user_stats (
            id INTEGER PRIMARY KEY DEFAULT 1,
            total_xp INTEGER DEFAULT 0,
            current_streak INTEGER DEFAULT 0,
            best_streak INTEGER DEFAULT 0
        )
    """)

    # 5. Achievements Table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS achievements (
            code TEXT PRIMARY KEY,
            title TEXT,
            description TEXT,
            icon TEXT,
            unlocked_at TEXT
        )
    """)

    # Safe Schema Migrations using PRAGMA (Index 1 of PRAGMA table_info is column name)
    # Check tasks columns
    tasks_cols = [c[1] for c in conn.execute("PRAGMA table_info(tasks)").fetchall()]
    if "time" not in tasks_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN time TEXT DEFAULT 'Morning'")
    if "xp" not in tasks_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN xp INTEGER DEFAULT 20")
    if "difficulty" not in tasks_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN difficulty TEXT DEFAULT 'Medium'")
    if "goal_id" not in tasks_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN goal_id INTEGER")

    # Check goals columns
    goals_cols = [c[1] for c in conn.execute("PRAGMA table_info(goals)").fetchall()]
    if "difficulty" not in goals_cols:
        conn.execute("ALTER TABLE goals ADD COLUMN difficulty TEXT DEFAULT 'Medium'")

    # Seed Default Settings if not existing
    default_settings = {
        "name": "Nihal",
        "start_date": "2026-08-01",  # Default starting around August to cover current date
        "end_date": "2026-10-29",    # 90 days total
        "daily_target": "5",
        "wakeup_time": "06:00",
        "sleep_time": "22:30",
        "theme": "dark"
    }
    for key, val in default_settings.items():
        conn.execute("""
            INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)
        """, (key, val))

    # Seed User Stats row if missing
    conn.execute("""
        INSERT OR IGNORE INTO user_stats (id, total_xp, current_streak, best_streak)
        VALUES (1, 0, 0, 0)
    """)

    # Seed Achievements if not existing
    default_achievements = [
        ("first_step", "First Step", "Complete your first task.", "🏁"),
        ("streak_3", "3 Day Warrior", "Maintain a 3-day streak.", "🔥"),
        ("streak_7", "7 Day Warrior", "Maintain a 7-day streak.", "⚡"),
        ("task_100", "Task Crusher", "Complete 100 tasks.", "💯"),
        ("knowledge_50", "Knowledge Seeker", "Complete 50 academic/coding tasks.", "🧠"),
        ("fitness_20", "Fitness Starter", "Complete 20 fitness tasks.", "💪")
    ]
    for code, title, desc, icon in default_achievements:
        conn.execute("""
            INSERT OR IGNORE INTO achievements (code, title, description, icon, unlocked_at)
            VALUES (?, ?, ?, ?, NULL)
        """, (code, title, desc, icon))

    conn.commit()
    conn.close()


# Ensure database initialization ALWAYS runs immediately when app is imported or started (for Gunicorn / WSGI / Render)
init_db()


def get_settings():
    conn = get_db()
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    conn.close()
    settings_dict = {row["key"]: row["value"] for row in rows}
    return settings_dict


def update_settings_db(new_settings):
    conn = get_db()
    for key, val in new_settings.items():
        conn.execute("""
            INSERT INTO settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
        """, (key, str(val)))
    conn.commit()
    conn.close()


# =========================
# WINTER ARC DATE SYSTEM
# =========================

def get_winter_arc_info():
    settings = get_settings()
    try:
        start = datetime.strptime(settings.get("start_date", "2026-08-01"), "%Y-%m-%d").date()
        end = datetime.strptime(settings.get("end_date", "2026-10-29"), "%Y-%m-%d").date()
    except ValueError:
        start = date(2026, 8, 1)
        end = date(2026, 10, 29)

    today = date.today()
    total_days = max((end - start).days + 1, 1)

    if today < start:
        return {
            "status": "upcoming",
            "is_active": False,
            "current_day": 0,
            "total_days": total_days,
            "days_remaining": (start - today).days,
            "current_week": 0,
            "start_date": str(start),
            "end_date": str(end)
        }
    elif today > end:
        return {
            "status": "completed",
            "is_active": False,
            "current_day": total_days,
            "total_days": total_days,
            "days_remaining": 0,
            "current_week": ((total_days - 1) // 7) + 1,
            "start_date": str(start),
            "end_date": str(end)
        }
    else:
        current_day = (today - start).days + 1
        days_remaining = (end - today).days
        current_week = ((current_day - 1) // 7) + 1
        return {
            "status": "active",
            "is_active": True,
            "current_day": current_day,
            "total_days": total_days,
            "days_remaining": days_remaining,
            "current_week": current_week,
            "start_date": str(start),
            "end_date": str(end)
        }


# =========================
# GAMIFICATION & STREAKS
# =========================

def get_level_info(total_xp):
    # Level thresholds: Level 1=0, Level 2=100, Level 3=250, Level 4=500, Level 5=850, Level 6=1300, Level 7=1850
    levels = [
        (1, 0, 100),
        (2, 100, 250),
        (3, 250, 500),
        (4, 500, 850),
        (5, 850, 1300),
        (6, 1300, 1850),
        (7, 1850, 2500)
    ]

    for lvl, min_xp, max_xp in levels:
        if total_xp < max_xp:
            current_level_xp = total_xp - min_xp
            level_span = max_xp - min_xp
            pct = min(round((current_level_xp / level_span) * 100), 100)
            return {
                "level": lvl,
                "current_xp": total_xp,
                "min_xp": min_xp,
                "next_level_xp": max_xp,
                "progress_xp": current_level_xp,
                "level_span": level_span,
                "percentage": pct
            }

    # For level > 7
    lvl = 7 + (total_xp - 1850) // 750
    min_xp = 1850 + (lvl - 7) * 750
    max_xp = min_xp + 750
    current_level_xp = total_xp - min_xp
    pct = min(round((current_level_xp / 750) * 100), 100)
    return {
        "level": lvl,
        "current_xp": total_xp,
        "min_xp": min_xp,
        "next_level_xp": max_xp,
        "progress_xp": current_level_xp,
        "level_span": 750,
        "percentage": pct
    }


def get_user_stats():
    conn = get_db()
    row = conn.execute("SELECT total_xp, current_streak, best_streak FROM user_stats WHERE id = 1").fetchone()
    conn.close()
    if not row:
        return {"total_xp": 0, "current_streak": 0, "best_streak": 0}
    return dict(row)


def update_streaks_and_stats():
    conn = get_db()
    
    # Calculate streak going backward from today
    today = date.today()
    current_day = today
    streak = 0

    # If today has tasks and all are completed, include today in streak
    # Otherwise if today has uncompleted tasks, start counting backward from yesterday
    today_tasks = conn.execute("SELECT completed FROM tasks WHERE task_date = ?", (str(today),)).fetchall()
    if today_tasks and all(t["completed"] == 1 for t in today_tasks):
        current_day = today
    else:
        current_day = today - timedelta(days=1)

    while True:
        tasks = conn.execute("SELECT completed FROM tasks WHERE task_date = ?", (str(current_day),)).fetchall()
        if not tasks:
            break
        if all(t["completed"] == 1 for t in tasks):
            streak += 1
            current_day -= timedelta(days=1)
        else:
            break

    # Get existing best streak
    stats_row = conn.execute("SELECT total_xp, best_streak FROM user_stats WHERE id = 1").fetchone()
    total_xp = stats_row["total_xp"] if stats_row else 0
    best_streak = stats_row["best_streak"] if stats_row else 0

    if streak > best_streak:
        best_streak = streak

    conn.execute("""
        UPDATE user_stats
        SET current_streak = ?, best_streak = ?
        WHERE id = 1
    """, (streak, best_streak))

    conn.commit()
    conn.close()
    return streak, best_streak, total_xp


def check_achievements():
    conn = get_db()

    stats = conn.execute("SELECT total_xp, current_streak, best_streak FROM user_stats WHERE id = 1").fetchone()
    current_streak = stats["current_streak"] if stats else 0
    best_streak = stats["best_streak"] if stats else 0

    total_completed = conn.execute("SELECT COUNT(*) FROM tasks WHERE completed = 1").fetchone()[0]
    
    academic_coding_completed = conn.execute("""
        SELECT COUNT(*) FROM tasks 
        WHERE completed = 1 AND category IN ('Academics', 'Python', 'Frontend', 'Cybersecurity')
    """).fetchone()[0]

    fitness_completed = conn.execute("""
        SELECT COUNT(*) FROM tasks 
        WHERE completed = 1 AND category = 'Fitness'
    """).fetchone()[0]

    unlocked_new = []

    def unlock(code):
        existing = conn.execute("SELECT unlocked_at FROM achievements WHERE code = ?", (code,)).fetchone()
        if existing and existing["unlocked_at"] is None:
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
            conn.execute("UPDATE achievements SET unlocked_at = ? WHERE code = ?", (now_str, code))
            unlocked_new.append(code)

    if total_completed >= 1:
        unlock("first_step")
    if max(current_streak, best_streak) >= 3:
        unlock("streak_3")
    if max(current_streak, best_streak) >= 7:
        unlock("streak_7")
    if total_completed >= 100:
        unlock("task_100")
    if academic_coding_completed >= 50:
        unlock("knowledge_50")
    if fitness_completed >= 20:
        unlock("fitness_20")

    conn.commit()
    conn.close()
    return unlocked_new


# =========================
# DAILY TASK GENERATOR
# =========================

def generate_today_tasks():
    winter_arc = get_winter_arc_info()
    # Do not generate tasks if before or after Winter Arc period
    if not winter_arc["is_active"]:
        return

    today = date.today()
    today_name = today.strftime("%A")

    conn = get_db()
    goals = conn.execute("""
        SELECT * FROM goals
        WHERE day = ? OR day = 'Everyday'
    """, (today_name,)).fetchall()

    daily_actions = {
        "Fitness": [
            "Do a 10-minute mobility routine and focus on proper form.",
            "Complete your workout with controlled reps and a 5-minute cooldown.",
            "Do a short cardio session and track your time.",
            "Focus on strength today while maintaining good form.",
            "Do a recovery and stretching session.",
            "Complete your workout without using your phone.",
            "Review your week and note one fitness improvement."
        ],
        "Academics": [
            "Study for 25 minutes, then solve 5 questions without notes.",
            "Review yesterday's material and explain it in your own words.",
            "Practice questions instead of rereading notes.",
            "Study one difficult concept and create a short summary.",
            "Take a timed mini-test and identify your weakest area.",
            "Revise important formulas and definitions using active recall.",
            "Review everything learned this week."
        ],
        "Python": [
            "Learn one concept and write 3 small programs using it.",
            "Solve 2 beginner coding problems without looking at solutions.",
            "Rewrite yesterday's code from memory.",
            "Build a tiny Python feature using today's concept.",
            "Debug a broken program and explain the error.",
            "Practice functions and write reusable code.",
            "Review this week's Python concepts and build a mini program."
        ],
        "Frontend": [
            "Build one small HTML component without a tutorial.",
            "Practice CSS layouts using Flexbox or Grid.",
            "Recreate a simple UI section from memory.",
            "Make one part of your project responsive.",
            "Add a small JavaScript interaction.",
            "Improve the UI of an existing project.",
            "Review your frontend work and refactor messy code."
        ],
        "Cybersecurity": [
            "Learn one basic cybersecurity concept and write 5 notes.",
            "Study networking fundamentals for 30 minutes.",
            "Practice Linux commands in a safe local environment.",
            "Learn one common vulnerability and its prevention.",
            "Complete one legal cybersecurity lab.",
            "Review authentication, passwords, and security practices.",
            "Summarize everything you learned this week."
        ],
        "Mental Health": [
            "Spend 10 minutes away from screens and clear your mind.",
            "Write down 3 things you're grateful for.",
            "Take a quiet walk without your phone.",
            "Journal what went well and what you can improve.",
            "Do 10 minutes of slow breathing or meditation.",
            "Spend time doing something you genuinely enjoy.",
            "Reflect on your week without judging yourself."
        ],
        "Self Care": [
            "Follow your skincare and hygiene routine consistently.",
            "Drink enough water and keep your routine simple.",
            "Organize your workspace for 10 minutes.",
            "Get some sunlight and fresh air.",
            "Prepare your clothes and essentials for tomorrow.",
            "Take extra care of your appearance today.",
            "Reset your room and prepare for the coming week."
        ]
    }

    task_guides = {
        "Fitness": {
            "duration": "30–45 minutes",
            "how": "Warm up first, perform exercises with controlled form, then cool down.",
            "finish": "Complete the full planned session."
        },
        "Academics": {
            "duration": "45–60 minutes",
            "how": "Study actively, make short notes, then solve questions without looking at answers.",
            "finish": "Solve at least 5 questions or explain topic from memory."
        },
        "Python": {
            "duration": "45–60 minutes",
            "how": "Learn the concept briefly, then write the code yourself. Avoid copying.",
            "finish": "Write and run at least one working program."
        },
        "Frontend": {
            "duration": "45–60 minutes",
            "how": "Build the feature yourself using HTML, CSS, or JavaScript.",
            "finish": "Have one working UI component or responsive layout."
        },
        "Cybersecurity": {
            "duration": "30–45 minutes",
            "how": "Learn concept and practice only inside legal labs or local sandbox environment.",
            "finish": "Write down 3–5 core takeaways."
        },
        "Mental Health": {
            "duration": "10–20 minutes",
            "how": "Put your phone away and give yourself uninterrupted quiet reflection.",
            "finish": "Complete full session without digital distractions."
        },
        "Self Care": {
            "duration": "15–30 minutes",
            "how": "Complete your personal routine mindfully and consistently.",
            "finish": "Finish entire routine."
        }
    }

    day_index = today.weekday()  # Monday is 0, Sunday is 6

    for goal in goals:
        existing = conn.execute("""
            SELECT id FROM tasks
            WHERE task_date = ?
            AND title = ?
            AND category = ?
        """, (str(today), goal["goal"], goal["category"])).fetchone()

        if existing:
            continue

        actions = daily_actions.get(
            goal["category"],
            ["Break this goal into one small actionable step and complete it today."]
        )
        daily_action = actions[day_index % len(actions)]

        guide = task_guides.get(
            goal["category"],
            {
                "duration": "30 minutes",
                "how": "Focus completely on the goal and avoid distractions.",
                "finish": "Complete one measurable action."
            }
        )

        details = (
            f"🎯 Goal:\n{goal['goal']}\n\n"
            f"🔥 Today's Action:\n{daily_action}\n\n"
            f"⏱️ Suggested Duration:\n{guide['duration']}\n\n"
            f"📝 How To Do It:\n{guide['how']}\n\n"
            f"🏁 Finish When:\n{guide['finish']}"
        )

        diff = goal["difficulty"] if "difficulty" in goal.keys() and goal["difficulty"] else "Medium"
        xp_value = 10 if diff == "Easy" else (30 if diff == "Hard" else 20)

        conn.execute("""
            INSERT INTO tasks
            (title, category, details, time, completed, task_date, xp, difficulty, goal_id)
            VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?)
        """, (
            goal["goal"],
            goal["category"],
            details,
            goal["time"],
            str(today),
            xp_value,
            diff,
            goal["id"]
        ))

    conn.commit()
    conn.close()


# =========================
# PROGRESS & STATS HELPERS
# =========================

def get_progress():
    conn = get_db()
    today = date.today()
    week_start = today - timedelta(days=today.weekday())

    tasks = conn.execute("""
        SELECT * FROM tasks
        WHERE task_date >= ?
    """, (str(week_start),)).fetchall()
    conn.close()

    total = len(tasks)
    completed = sum(task["completed"] for task in tasks)
    percentage = round((completed / total) * 100) if total else 0
    return total, completed, percentage


def get_weekly_stats():
    conn = get_db()
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    
    days_data = []
    day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

    for i, dname in enumerate(day_names):
        d_date = week_start + timedelta(days=i)
        date_str = str(d_date)

        rows = conn.execute("SELECT completed FROM tasks WHERE task_date = ?", (date_str,)).fetchall()
        tot = len(rows)
        comp = sum(1 for r in rows if r["completed"] == 1)
        days_data.append({
            "day": dname,
            "short": dname[:3],
            "date": d_date.strftime("%b %d"),
            "is_today": d_date == today,
            "total": tot,
            "completed": comp
        })

    conn.close()
    return days_data


# =========================
# ROUTES
# =========================

@app.route("/")
def index():
    generate_today_tasks()
    current_streak, best_streak, total_xp = update_streaks_and_stats()
    check_achievements()

    conn = get_db()
    today_str = str(date.today())

    tasks = conn.execute("""
        SELECT * FROM tasks
        WHERE task_date = ?
        ORDER BY
        CASE time
            WHEN 'Morning' THEN 1
            WHEN 'Afternoon' THEN 2
            WHEN 'Evening' THEN 3
            ELSE 4
        END, id ASC
    """, (today_str,)).fetchall()
    conn.close()

    # Load Quote deterministically based on date ordinal
    try:
        with open("data/quotes.json", "r", encoding="utf-8") as f:
            quotes = json.load(f)
        quote_index = date.today().toordinal() % len(quotes)
        quote = quotes[quote_index]
    except Exception:
        quote = "Discipline beats motivation every single time."

    settings = get_settings()
    user_name = settings.get("name", "Nihal")
    daily_target = int(settings.get("daily_target", "5"))

    today_total = len(tasks)
    today_completed = sum(1 for t in tasks if t["completed"] == 1)
    target_percentage = min(round((today_completed / daily_target) * 100), 100) if daily_target > 0 else 0

    level_info = get_level_info(total_xp)
    winter_arc = get_winter_arc_info()

    return render_template(
        "index.html",
        tasks=tasks,
        quote=quote,
        user_name=user_name,
        today_completed=today_completed,
        today_total=today_total,
        daily_target=daily_target,
        target_percentage=target_percentage,
        streak=current_streak,
        best_streak=best_streak,
        level_info=level_info,
        winter_arc=winter_arc,
        settings=settings,
        today=date.today().strftime("%A, %d %B %Y")
    )


@app.route("/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        new_data = {
            "name": request.form.get("name", "Nihal").strip(),
            "start_date": request.form.get("start_date", "2026-08-01").strip(),
            "end_date": request.form.get("end_date", "2026-10-29").strip(),
            "daily_target": request.form.get("daily_target", "5").strip(),
            "wakeup_time": request.form.get("wakeup_time", "06:00").strip(),
            "sleep_time": request.form.get("sleep_time", "22:30").strip()
        }
        update_settings_db(new_data)
        flash("Settings saved successfully!", "success")
        return redirect("/settings")

    settings_dict = get_settings()
    winter_arc = get_winter_arc_info()
    return render_template("settings.html", settings=settings_dict, winter_arc=winter_arc)


@app.route("/goals", methods=["GET", "POST"])
def goals():
    conn = get_db()
    duplicate_error = None

    if request.method == "POST":
        category = request.form.get("category", "Fitness")
        time = request.form.get("time", "Morning")
        goal_text = request.form.get("goal", "").strip()
        day = request.form.get("day", "Everyday")
        difficulty = request.form.get("difficulty", "Medium")

        if goal_text:
            # Check for duplicate goals
            existing = conn.execute("""
                SELECT id FROM goals
                WHERE category = ? AND time = ? AND goal = ? AND day = ?
            """, (category, time, goal_text, day)).fetchone()

            if existing:
                duplicate_error = f"Goal '{goal_text}' already exists for {day} ({time}) in {category}!"
            else:
                conn.execute("""
                    INSERT INTO goals (category, time, goal, day, difficulty)
                    VALUES (?, ?, ?, ?, ?)
                """, (category, time, goal_text, day, difficulty))
                conn.commit()
                conn.close()
                return redirect("/weekly")

    goals_list = conn.execute("SELECT * FROM goals ORDER BY id DESC").fetchall()
    conn.close()

    return render_template("goals.html", goals=goals_list, duplicate_error=duplicate_error)


@app.route("/edit-goal/<int:goal_id>", methods=["GET", "POST"])
def edit_goal(goal_id):
    conn = get_db()
    goal_item = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
    if not goal_item:
        conn.close()
        return redirect("/weekly")

    if request.method == "POST":
        category = request.form.get("category")
        time = request.form.get("time")
        goal_text = request.form.get("goal", "").strip()
        day = request.form.get("day")
        difficulty = request.form.get("difficulty", "Medium")

        if goal_text:
            conn.execute("""
                UPDATE goals
                SET category = ?, time = ?, goal = ?, day = ?, difficulty = ?
                WHERE id = ?
            """, (category, time, goal_text, day, difficulty, goal_id))
            conn.commit()
            conn.close()
            return redirect("/weekly")

    conn.close()
    return render_template("edit_goal.html", goal=goal_item)


@app.route("/delete-goal/<int:goal_id>")
def delete_goal(goal_id):
    conn = get_db()
    conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,))
    conn.commit()
    conn.close()
    return redirect("/weekly")


@app.route("/weekly")
def weekly():
    conn = get_db()
    goals_list = conn.execute("""
        SELECT * FROM goals
        ORDER BY
        CASE day
            WHEN 'Everyday' THEN 1
            WHEN 'Monday' THEN 2
            WHEN 'Tuesday' THEN 3
            WHEN 'Wednesday' THEN 4
            WHEN 'Thursday' THEN 5
            WHEN 'Friday' THEN 6
            WHEN 'Saturday' THEN 7
            WHEN 'Sunday' THEN 8
        END,
        CASE time
            WHEN 'Morning' THEN 1
            WHEN 'Afternoon' THEN 2
            WHEN 'Evening' THEN 3
            ELSE 4
        END
    """).fetchall()
    conn.close()

    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return render_template("weekly.html", goals=goals_list, days=days)


@app.route("/progress")
def progress():
    conn = get_db()

    tasks = conn.execute("SELECT * FROM tasks ORDER BY task_date DESC").fetchall()
    total_tasks = len(tasks)
    completed_tasks = sum(1 for t in tasks if t["completed"] == 1)
    remaining_tasks = total_tasks - completed_tasks
    completion_percentage = round((completed_tasks / total_tasks) * 100) if total_tasks else 0

    stats = conn.execute("SELECT total_xp, current_streak, best_streak FROM user_stats WHERE id = 1").fetchone()
    total_xp = stats["total_xp"] if stats else 0
    current_streak = stats["current_streak"] if stats else 0
    best_streak = stats["best_streak"] if stats else 0

    achievements = conn.execute("SELECT * FROM achievements").fetchall()
    conn.close()

    level_info = get_level_info(total_xp)
    winter_arc = get_winter_arc_info()
    weekly_stats = get_weekly_stats()

    return render_template(
        "progress.html",
        total=total_tasks,
        completed=completed_tasks,
        remaining=remaining_tasks,
        percentage=completion_percentage,
        streak=current_streak,
        best_streak=best_streak,
        total_xp=total_xp,
        level_info=level_info,
        winter_arc=winter_arc,
        weekly_stats=weekly_stats,
        achievements=achievements
    )


@app.route("/complete/<int:task_id>")
def complete(task_id):
    conn = get_db()
    task = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()

    if task and task["completed"] == 0:
        xp_gain = task["xp"] if "xp" in task.keys() and task["xp"] else 20
        conn.execute("UPDATE tasks SET completed = 1 WHERE id = ?", (task_id,))
        conn.execute("UPDATE user_stats SET total_xp = total_xp + ? WHERE id = 1", (xp_gain,))
        conn.commit()

    conn.close()

    update_streaks_and_stats()
    check_achievements()

    return redirect("/")


@app.route("/api/complete/<int:task_id>", methods=["POST"])
def api_complete(task_id):
    conn = get_db()
    task = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()

    if not task:
        conn.close()
        return jsonify({"error": "Task not found"}), 404

    xp_gained = 0
    if task["completed"] == 0:
        xp_gained = task["xp"] if "xp" in task.keys() and task["xp"] else 20
        conn.execute("UPDATE tasks SET completed = 1 WHERE id = ?", (task_id,))
        conn.execute("UPDATE user_stats SET total_xp = total_xp + ? WHERE id = 1", (xp_gained,))
        conn.commit()

    # Check if all today's tasks are completed
    today_tasks = conn.execute("SELECT completed FROM tasks WHERE task_date = ?", (task["task_date"],)).fetchall()
    all_today_completed = all(t["completed"] == 1 for t in today_tasks) if today_tasks else False

    conn.close()

    streak, best_streak, total_xp = update_streaks_and_stats()
    new_unlocked = check_achievements()
    level_info = get_level_info(total_xp)

    return jsonify({
        "success": True,
        "xp_gained": xp_gained,
        "total_xp": total_xp,
        "level_info": level_info,
        "streak": streak,
        "best_streak": best_streak,
        "all_today_completed": all_today_completed,
        "new_unlocked": new_unlocked
    })


# =========================
# START APP
# =========================

if __name__ == "__main__":
    init_db()
    print("❄️ Winter Arc Tracker running on http://127.0.0.1:5001")
    app.run(debug=True, host="0.0.0.0", port=5001)