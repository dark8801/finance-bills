#!/usr/bin/env python3
"""财务报单管理系统 - 多用户支持"""

import os
import sqlite3
import datetime
import uuid
import shutil
import hashlib
from pathlib import Path
from functools import wraps

from flask import (Flask, render_template, request, redirect, url_for,
                   jsonify, send_file, abort, session)

from PIL import Image

# --- 配置 ---
PHOTOS_DIR = os.environ.get('PHOTOS_DIR', '/photos')
DATA_DIR = os.environ.get('DATA_DIR', '/data')
THUMBS_DIR = os.path.join(PHOTOS_DIR, '.thumbs')
THUMB_SIZE = (600, 600)
DATABASE = os.path.join(DATA_DIR, 'finance.db')
ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp'}
MAX_FILE_SIZE = 100 * 1024 * 1024
SESSION_KEY = os.environ.get('SESSION_KEY', 'finance_bill_secret_key_2025')

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = MAX_FILE_SIZE
app.secret_key = SESSION_KEY


# ============================================================
# 认证系统 - 所有账户均可上传/查看/删除
# ============================================================
def hash_password(password):
    return hashlib.sha256(f'finance_{password}'.encode()).hexdigest()


def get_accounts_file():
    return os.path.join(DATA_DIR, '.accounts')


def init_accounts():
    """初始化默认账户: admin/jmcw"""
    os.makedirs(DATA_DIR, exist_ok=True)
    f = get_accounts_file()
    if not os.path.exists(f):
        with open(f, 'w', encoding='utf-8') as fh:
            fh.write(f"admin|{hash_password('jmcw')}\n")


def verify_account(username, password):
    """验证账户，返回 True/False"""
    f = get_accounts_file()
    if not os.path.exists(f):
        return False
    pwd_hash = hashlib.sha256(f'finance_{password}'.encode()).hexdigest()
    with open(f, 'r', encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            parts = line.split('|')
            if len(parts) >= 2 and parts[0] == username and parts[1] == pwd_hash:
                return True
    return False


def get_all_accounts():
    """获取所有账户名"""
    f = get_accounts_file()
    accounts = []
    if os.path.exists(f):
        with open(f, 'r', encoding='utf-8') as fh:
            for line in fh:
                line = line.strip()
                if line:
                    parts = line.split('|')
                    if parts:
                        accounts.append(parts[0])
    return accounts


def account_exists(username):
    """检查账户是否已存在"""
    return username in get_all_accounts()


def add_account(username, password):
    """添加新账户"""
    if account_exists(username):
        return False
    f = get_accounts_file()
    with open(f, 'a', encoding='utf-8') as fh:
        fh.write(f"{username}|{hash_password(password)}\n")
    return True


def delete_account(username):
    """删除账户（不允许删除 admin）"""
    if username == 'admin':
        return False
    f = get_accounts_file()
    lines = []
    with open(f, 'r', encoding='utf-8') as fh:
        for line in fh:
            if line.strip().split('|')[0] != username:
                lines.append(line)
    with open(f, 'w', encoding='utf-8') as fh:
        fh.writelines(lines)
    return True


def change_password(username, new_password):
    """修改密码"""
    f = get_accounts_file()
    lines = []
    with open(f, 'r', encoding='utf-8') as fh:
        for line in fh:
            parts = line.strip().split('|')
            if len(parts) >= 2 and parts[0] == username:
                lines.append(f"{username}|{hash_password(new_password)}\n")
            else:
                lines.append(line if line.endswith('\n') else line + '\n')
    with open(f, 'w', encoding='utf-8') as fh:
        fh.writelines(lines)


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('logged_in'):
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    """要求管理员权限（仅用于用户管理）"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('logged_in'):
            return redirect(url_for('login'))
        if session.get('username') != 'admin':
            abort(403)
        return f(*args, **kwargs)
    return decorated


# ============================================================
# 数据库
# ============================================================
def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(THUMBS_DIR, exist_ok=True)
    conn = get_db()
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            photo_name TEXT NOT NULL,
            file_path TEXT NOT NULL,
            photo_date TEXT NOT NULL,
            photo_time TEXT,
            upload_time TEXT DEFAULT (datetime('now','localtime')),
            file_size INTEGER,
            uploader TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_photos_date ON photos(photo_date);
        CREATE INDEX IF NOT EXISTS idx_photos_name ON photos(photo_name);
        CREATE INDEX IF NOT EXISTS idx_photos_uploader ON photos(uploader);
    ''')
    conn.commit()
    conn.close()


# ============================================================
# 工具函数
# ============================================================
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def create_thumbnail(filepath, thumb_path):
    try:
        os.makedirs(os.path.dirname(thumb_path), exist_ok=True)
        with Image.open(filepath) as img:
            img.thumbnail(THUMB_SIZE, Image.LANCZOS)
            if img.mode in ('RGBA', 'P', 'LA'):
                bg = Image.new('RGB', img.size, (255, 255, 255))
                if img.mode == 'P':
                    img = img.convert('RGBA')
                bg.paste(img, mask=img.split()[-1] if img.mode == 'RGBA' else None)
                img = bg
            elif img.mode != 'RGB':
                img = img.convert('RGB')
            img.save(thumb_path, 'JPEG', quality=85, optimize=True)
    except Exception as e:
        print(f"缩略图生成失败: {e}")


def format_size(size_bytes):
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.1f} MB"


def sanitize_filename(name):
    """清理文件名，移除危险字符但保留中文"""
    dangerous = ['/', '\\', '\0', '\n', '\r', '<', '>', '|', '"', '*', '?']
    for c in dangerous:
        name = name.replace(c, '')
    name = name.strip(' .')
    return name or '未命名'


# ============================================================
# 扫描已有照片
# ============================================================
def scan_existing_photos():
    conn = get_db()
    existing = set(row[0] for row in conn.execute('SELECT file_path FROM photos').fetchall())
    imported, skipped, errors = 0, 0, 0

    if not os.path.isdir(PHOTOS_DIR):
        return imported, skipped, errors

    for root, dirs, files in os.walk(PHOTOS_DIR):
        if '.thumbs' in root.split(os.sep):
            continue
        for fname in files:
            ext = os.path.splitext(fname)[1].lower()
            if ext not in ALLOWED_EXTENSIONS:
                continue
            abs_path = os.path.join(root, fname)
            rel_path = os.path.relpath(abs_path, PHOTOS_DIR).replace('\\', '/')
            if rel_path in existing:
                skipped += 1
                continue
            try:
                file_size = os.path.getsize(abs_path)
                if file_size < 1024:
                    continue

                photo_name = os.path.splitext(fname)[0]

                parts = Path(rel_path).parts
                photo_date = datetime.date.today()
                if len(parts) >= 3 and parts[0].isdigit():
                    try:
                        photo_date = datetime.date(int(parts[0]), int(parts[1]), int(parts[2]))
                    except (ValueError, IndexError):
                        pass

                photo_time = datetime.datetime.now().strftime('%H:%M:%S')

                thumb_rel_dir = os.path.join('.thumbs', os.path.dirname(rel_path))
                thumb_filename = fname.rsplit('.', 1)[0] + '.jpg'
                thumb_path = os.path.join(PHOTOS_DIR, thumb_rel_dir, thumb_filename)
                create_thumbnail(abs_path, thumb_path)

                upload_time = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                conn.execute('''
                    INSERT INTO photos (photo_name, file_path, photo_date, photo_time,
                                        upload_time, file_size, uploader)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                ''', (photo_name, rel_path, photo_date.strftime('%Y-%m-%d'),
                      photo_time, upload_time, file_size, '扫描导入'))
                existing.add(rel_path)
                imported += 1
            except Exception as e:
                print(f"扫描失败 {abs_path}: {e}")
                errors += 1

    conn.commit()
    conn.close()
    return imported, skipped, errors


# ============================================================
# 路由 - 认证
# ============================================================
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        if verify_account(username, password):
            session['logged_in'] = True
            session['username'] = username
            session['login_time'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            next_page = request.args.get('next', '/')
            return redirect(next_page)
        return render_template('login.html', error='账号或密码错误')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/change_password', methods=['GET', 'POST'])
@login_required
def change_password():
    if request.method == 'POST':
        old_pwd = request.form.get('old_password', '')
        new_pwd = request.form.get('new_password', '')
        confirm_pwd = request.form.get('confirm_password', '')

        if not verify_account(session.get('username', ''), old_pwd):
            return render_template('change_password.html', error='原密码错误')
        if len(new_pwd) < 4:
            return render_template('change_password.html', error='新密码至少4个字符')
        if new_pwd != confirm_pwd:
            return render_template('change_password.html', error='两次密码不一致')

        change_password(session['username'], new_pwd)
        session.clear()
        return render_template('login.html', msg='密码已修改，请重新登录')

    return render_template('change_password.html')


# ============================================================
# 路由 - 用户管理（仅 admin）
# ============================================================
@app.route('/manage_users', methods=['GET', 'POST'])
@admin_required
def manage_users():
    if request.method == 'POST':
        action = request.form.get('action', '')

        if action == 'add':
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '').strip()
            confirm = request.form.get('confirm_password', '').strip()

            if not username or not password:
                return render_template('manage_users.html',
                                       accounts=get_all_accounts(),
                                       error='用户名和密码不能为空')
            if len(username) < 2:
                return render_template('manage_users.html',
                                       accounts=get_all_accounts(),
                                       error='用户名至少2个字符')
            if len(password) < 4:
                return render_template('manage_users.html',
                                       accounts=get_all_accounts(),
                                       error='密码至少4个字符')
            if password != confirm:
                return render_template('manage_users.html',
                                       accounts=get_all_accounts(),
                                       error='两次密码不一致')
            if not add_account(username, password):
                return render_template('manage_users.html',
                                       accounts=get_all_accounts(),
                                       error=f'用户 "{username}" 已存在')

            return render_template('manage_users.html',
                                   accounts=get_all_accounts(),
                                   msg=f'用户 "{username}" 添加成功')

        elif action == 'delete':
            username = request.form.get('del_username', '').strip()
            if username:
                delete_account(username)
            return render_template('manage_users.html',
                                   accounts=get_all_accounts(),
                                   msg=f'用户 "{username}" 已删除')

    return render_template('manage_users.html', accounts=get_all_accounts())


# ============================================================
# 路由 - 查看类
# ============================================================
@app.route('/')
@login_required
def index():
    today = datetime.date.today()
    return redirect(url_for('view_date', year=today.year, month=today.month, day=today.day))


@app.route('/d/<int:year>/<int:month>/<int:day>')
@login_required
def view_date(year, month, day):
    try:
        date = datetime.date(year, month, day)
    except ValueError:
        abort(404)

    date_str = date.strftime('%Y-%m-%d')
    conn = get_db()
    photos = conn.execute('''
        SELECT * FROM photos WHERE photo_date = ?
        ORDER BY photo_time DESC, id DESC
    ''', (date_str,)).fetchall()

    photo_list = [dict(p) for p in photos]
    photo_count = len(photo_list)
    conn.close()

    prev_day = date - datetime.timedelta(days=1)
    next_day = date + datetime.timedelta(days=1)
    today = datetime.date.today()

    return render_template('date.html',
                           date=date, today=today,
                           photos=photo_list,
                           photo_count=photo_count,
                           prev_day=prev_day, next_day=next_day)


@app.route('/search')
@login_required
def search():
    q = request.args.get('q', '').strip()
    date_from = request.args.get('from', '').strip()
    date_to = request.args.get('to', '').strip()
    uploader = request.args.get('uploader', '').strip()
    conn = get_db()
    conditions, params = [], []
    if q:
        conditions.append('photo_name LIKE ?')
        params.append(f'%{q}%')
    if date_from:
        conditions.append('photo_date >= ?')
        params.append(date_from)
    if date_to:
        conditions.append('photo_date <= ?')
        params.append(date_to)
    if uploader:
        conditions.append('uploader LIKE ?')
        params.append(f'%{uploader}%')
    where = ' AND '.join(conditions) if conditions else '1=1'
    rows = conn.execute(f'''
        SELECT * FROM photos WHERE {where}
        ORDER BY photo_date DESC, photo_time DESC, id DESC LIMIT 500
    ''', params).fetchall()

    grouped = {}
    for r in rows:
        d = r['photo_date']
        if d not in grouped:
            grouped[d] = []
        grouped[d].append(dict(r))
    conn.close()
    return render_template('search.html',
                           results=grouped,
                           q=q, date_from=date_from, date_to=date_to,
                           uploader=uploader,
                           total=len(rows))


# ============================================================
# 路由 - 上传（所有登录用户均可）
# ============================================================
@app.route('/upload', methods=['GET', 'POST'])
@login_required
def upload():
    if request.method == 'POST':
        photo_name = request.form.get('photo_name', '').strip()
        if not photo_name:
            return render_template('upload.html',
                                   error='请输入报单名称',
                                   today=datetime.date.today().strftime('%Y-%m-%d'))

        date_str = request.form.get('photo_date', '').strip()
        if date_str:
            try:
                target_date = datetime.datetime.strptime(date_str, '%Y-%m-%d').date()
            except ValueError:
                target_date = datetime.date.today()
        else:
            target_date = datetime.date.today()

        files = request.files.getlist('photos')
        if not files or all(f.filename == '' for f in files):
            return render_template('upload.html',
                                   error='请选择照片文件',
                                   today=datetime.date.today().strftime('%Y-%m-%d'))

        conn = get_db()
        saved_count = 0
        upload_time = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        photo_time = datetime.datetime.now().strftime('%H:%M:%S')
        temp_dir = os.path.join(DATA_DIR, 'temp_upload')
        os.makedirs(temp_dir, exist_ok=True)
        username = session.get('username', '')

        valid_files = [f for f in files if f and allowed_file(f.filename)]
        for i, file in enumerate(valid_files):
            temp_path = os.path.join(temp_dir, f"{uuid.uuid4().hex}")
            file.save(temp_path)

            ext = file.filename.rsplit('.', 1)[1].lower()
            safe_name = sanitize_filename(photo_name)

            # 文件名：上传者_报单名称.ext，多文件加编号
            if len(valid_files) > 1:
                filename = f"{username}_{safe_name} ({i+1}).{ext}"
            else:
                filename = f"{username}_{safe_name}.{ext}"

            # 日期文件夹：YYYY/MM/DD/
            rel_dir = os.path.join(str(target_date.year),
                                   f"{target_date.month:02d}",
                                   f"{target_date.day:02d}")
            abs_dir = os.path.join(PHOTOS_DIR, rel_dir)
            os.makedirs(abs_dir, exist_ok=True)

            final_path = os.path.join(abs_dir, filename)

            # 处理文件名冲突
            if os.path.exists(final_path):
                base_name = os.path.splitext(filename)[0]
                counter = 1
                while os.path.exists(os.path.join(abs_dir, f"{base_name}_{counter}.{ext}")):
                    counter += 1
                filename = f"{base_name}_{counter}.{ext}"
                final_path = os.path.join(abs_dir, filename)

            shutil.move(temp_path, final_path)

            # 生成缩略图
            thumb_rel_dir = os.path.join('.thumbs', rel_dir)
            thumb_filename = os.path.splitext(filename)[0] + '.jpg'
            thumb_path = os.path.join(PHOTOS_DIR, thumb_rel_dir, thumb_filename)
            create_thumbnail(final_path, thumb_path)

            file_size = os.path.getsize(final_path)
            rel_path = rel_dir + '/' + filename

            conn.execute('''
                INSERT INTO photos (photo_name, file_path, photo_date, photo_time,
                                    upload_time, file_size, uploader)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (safe_name, rel_path, target_date.strftime('%Y-%m-%d'),
                  photo_time, upload_time, file_size, username))
            saved_count += 1

        conn.commit()
        conn.close()

        if saved_count > 0:
            return redirect(url_for('view_date', year=target_date.year,
                                    month=target_date.month, day=target_date.day))
        else:
            return render_template('upload.html',
                                   error='没有有效的照片文件',
                                   today=datetime.date.today().strftime('%Y-%m-%d'))

    return render_template('upload.html',
                           today=datetime.date.today().strftime('%Y-%m-%d'))


# ============================================================
# 路由 - 删除
# ============================================================
@app.route('/delete/<int:photo_id>', methods=['POST'])
@login_required
def delete_photo(photo_id):
    conn = get_db()
    photo = conn.execute('SELECT * FROM photos WHERE id = ?', (photo_id,)).fetchone()
    if not photo:
        conn.close()
        abort(404)

    abs_path = os.path.join(PHOTOS_DIR, photo['file_path'])
    if os.path.exists(abs_path):
        os.remove(abs_path)

    thumb_dir = os.path.join(PHOTOS_DIR, '.thumbs', os.path.dirname(photo['file_path']))
    if os.path.exists(thumb_dir):
        base = os.path.basename(photo['file_path']).rsplit('.', 1)[0]
        for ext in ['jpg', 'png']:
            tp = os.path.join(thumb_dir, base + '.' + ext)
            if os.path.exists(tp):
                os.remove(tp)

    conn.execute('DELETE FROM photos WHERE id = ?', (photo_id,))
    conn.commit()
    conn.close()

    try:
        parent = os.path.dirname(abs_path)
        if os.path.isdir(parent) and not os.listdir(parent):
            os.rmdir(parent)
            grandparent = os.path.dirname(parent)
            if os.path.isdir(grandparent) and not os.listdir(grandparent):
                os.rmdir(grandparent)
    except Exception:
        pass

    return redirect(request.headers.get('Referer', '/'))


# ============================================================
# 路由 - 扫描
# ============================================================
@app.route('/scan')
@login_required
def scan_photos():
    imported, skipped, errors = scan_existing_photos()
    return jsonify({'imported': imported, 'skipped': skipped, 'errors': errors})


# ============================================================
# 静态文件服务
# ============================================================
@app.route('/p/<path:filepath>')
@login_required
def serve_photo(filepath):
    abs_path = os.path.join(PHOTOS_DIR, filepath)
    if not os.path.exists(abs_path):
        abort(404)
    return send_file(abs_path)


@app.route('/t/<path:filepath>')
@login_required
def serve_thumb(filepath):
    abs_path = os.path.join(PHOTOS_DIR, '.thumbs', filepath)
    if not os.path.exists(abs_path):
        abs_path = os.path.join(PHOTOS_DIR, filepath)
        if not os.path.exists(abs_path):
            abort(404)
    return send_file(abs_path)


# ============================================================
# API
# ============================================================
@app.route('/api/search')
@login_required
def api_search():
    q = request.args.get('q', '').strip()
    if not q:
        return jsonify([])
    conn = get_db()
    rows = conn.execute('''
        SELECT DISTINCT photo_name FROM photos WHERE photo_name LIKE ?
        ORDER BY photo_name LIMIT 20
    ''', (f'%{q}%',)).fetchall()
    conn.close()
    return jsonify([r['photo_name'] for r in rows])


@app.route('/api/stats')
@login_required
def api_stats():
    conn = get_db()
    total_photos = conn.execute('SELECT COUNT(*) as c FROM photos').fetchone()['c']
    conn.close()

    disk_count = 0
    if os.path.isdir(PHOTOS_DIR):
        for root, dirs, files in os.walk(PHOTOS_DIR):
            if '.thumbs' in root.split(os.sep):
                continue
            for f in files:
                if os.path.splitext(f)[1].lower() in ALLOWED_EXTENSIONS:
                    disk_count += 1

    return jsonify({
        'total_photos': total_photos,
        'disk_files': disk_count,
        'unscanned': max(0, disk_count - total_photos)
    })


# ============================================================
# 错误页
# ============================================================
@app.errorhandler(403)
def forbidden(e):
    return render_template('forbidden.html'), 403


# ============================================================
# 模板上下文
# ============================================================
@app.context_processor
def inject_globals():
    return {
        'format_size': format_size,
        'now': datetime.datetime.now(),
        'logged_in': session.get('logged_in', False),
        'username': session.get('username', ''),
        'is_admin': session.get('username') == 'admin',
    }


# ============================================================
# 启动
# ============================================================
init_accounts()
init_db()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
