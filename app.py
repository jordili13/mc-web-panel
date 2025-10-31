# ================================================
# eventlet ve monkey_patch MUTLAKA
# dosyanın EN BAŞINDA olmalı.
import eventlet
eventlet.monkey_patch() 
# ================================================

import os
import subprocess
import shutil
import json
import datetime
import time 
import re
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, g, send_file
from flask_socketio import SocketIO, emit
from collections import deque
from werkzeug.utils import secure_filename

# --- Uygulama Yapılandırması ---
app = Flask(__name__)
app.config['SECRET_KEY'] = 'bu_v2_anahtari_daha_da_gizli_olsun_456!'
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024 

# --- Proje Klasör Yolları ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SERVERS_DIR = os.path.join(BASE_DIR, 'servers')
SURUMLER_DIR = os.path.join(BASE_DIR, 'surumler')
BACKUPS_DIR = os.path.join(BASE_DIR, 'backups')
TEMP_DIR = os.path.join(BASE_DIR, 'temp_files')

# --- Klasörlerin varlığından emin ol ---
os.makedirs(SERVERS_DIR, exist_ok=True)
os.makedirs(SURUMLER_DIR, exist_ok=True)
os.makedirs(BACKUPS_DIR, exist_ok=True)
os.makedirs(TEMP_DIR, exist_ok=True)

socketio = SocketIO(app, async_mode='eventlet')
running_servers = {}

# --- Kimlik Doğrulama ---
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'logged_in' not in session:
            if request and hasattr(request, 'sid') and request.sid:
                emit('auth_error', {'message': 'Giriş yapılmamış.'})
                return
            flash('Bu sayfayı görüntülemek için lütfen giriş yapın.', 'danger')
            return redirect(url_for('login'))
        g.user = session.get('username')
        return f(*args, **kwargs)
    return decorated_function

# --- Sayfa Rotaları ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        if request.form['username'] == 'Ali' and request.form['password'] == 'Qawsedrf1.':
            session['logged_in'] = True
            session['username'] = 'Ali'
            return redirect(url_for('index'))
        else:
            flash('Geçersiz kullanıcı adı veya şifre.', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Başarıyla çıkış yaptınız.', 'info')
    return redirect(url_for('login'))

@app.route('/')
@login_required
def index():
    server_folders = [d for d in os.listdir(SERVERS_DIR) if os.path.isdir(os.path.join(SERVERS_DIR, d))]
    sunucular_listesi = []
    for server_name in server_folders:
        status = 'active' if server_name in running_servers else 'inactive'
        description = ""
        settings_path = os.path.join(SERVERS_DIR, server_name, 'panel_settings.json')
        if os.path.exists(settings_path):
            try:
                with open(settings_path, 'r') as f:
                    settings = json.load(f)
                    description = settings.get('description', '')
            except Exception as e:
                print(f"[{server_name}] panel_settings.json okuma hatası: {e}")
        sunucular_listesi.append({
            'name': server_name,
            'status': status,
            'description': description
        })
    return render_template('index.html', sunucular=sunucular_listesi)

@app.route('/create_server')
@login_required
def create_server_page():
    surumler = [f for f in os.listdir(SURUMLER_DIR) if f.endswith('.jar')]
    ram_options = list(range(2, 11)) 
    return render_template('create_server.html', surumler=surumler, ram_options=ram_options)

@app.route('/server/<server_name>')
@login_required
def manage_server(server_name):
    server_path = os.path.join(SERVERS_DIR, server_name)
    if not os.path.isdir(server_path):
        flash(f"'{server_name}' adında bir sunucu bulunamadı.", 'danger')
        return redirect(url_for('index'))
    status = 'active' if server_name in running_servers else 'inactive'
    return render_template('manage_server.html', server_name=server_name, status=status)

# --- Plugin/Dünya Rotaları ---
@app.route('/server/<server_name>/upload_plugin', methods=['POST'])
@login_required
def upload_plugin(server_name):
    server_path = os.path.join(SERVERS_DIR, server_name)
    plugins_dir = os.path.join(server_path, 'plugins')
    if not os.path.isdir(server_path):
        flash('Sunucu bulunamadı.', 'danger'); return redirect(url_for('index'))
    if 'plugin_file' not in request.files:
        flash('Dosya seçilmedi.', 'danger'); return redirect(url_for('manage_server', server_name=server_name))
    file = request.files['plugin_file']
    if file.filename == '':
        flash('Dosya seçilmedi.', 'danger'); return redirect(url_for('manage_server', server_name=server_name))
    if file and file.filename.endswith('.jar'):
        os.makedirs(plugins_dir, exist_ok=True)
        filename = secure_filename(file.filename)
        file_path = os.path.join(plugins_dir, filename)
        try:
            file.save(file_path)
            flash(f"'{filename}' başarıyla yüklendi. Değişikliklerin etkili olması için sunucuyu yeniden başlatın.", 'success')
        except Exception as e:
            flash(f"Dosya yüklenirken hata oluştu: {e}", 'danger')
    else:
        flash('Geçersiz dosya. Sadece .jar uzantılı dosyalar yüklenebilir.', 'danger')
    return redirect(url_for('manage_server', server_name=server_name))

@app.route('/server/<server_name>/download_worlds')
@login_required
def download_worlds(server_name):
    server_path = os.path.join(SERVERS_DIR, server_name)
    if not os.path.isdir(server_path):
        flash('Sunucu bulunamadı.', 'danger'); return redirect(url_for('index'))
    timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    zip_filename = f"{server_name}_worlds_{timestamp}"
    zip_path_base = os.path.join(TEMP_DIR, zip_filename)
    world_folders = ['world', 'world_nether', 'world_the_end']
    try:
        temp_world_zip_dir = os.path.join(TEMP_DIR, f"temp_{server_name}")
        if os.path.exists(temp_world_zip_dir): shutil.rmtree(temp_world_zip_dir)
        os.makedirs(temp_world_zip_dir)
        found_worlds = False
        for folder in world_folders:
            source_folder = os.path.join(server_path, folder)
            if os.path.isdir(source_folder):
                shutil.copytree(source_folder, os.path.join(temp_world_zip_dir, folder)); found_worlds = True
        if not found_worlds:
            flash("Sunucu klasöründe 'world' dizinleri bulunamadı.", "danger")
            return redirect(url_for('manage_server', server_name=server_name))
        final_zip_path = shutil.make_archive(zip_path_base, 'zip', temp_world_zip_dir)
        shutil.rmtree(temp_world_zip_dir)
        return send_file(final_zip_path, as_attachment=True, download_name=f"{server_name}_worlds.zip")
    except Exception as e:
        print(f"Dünya indirme hatası: {e}")
        flash(f"Dünyalar indirilirken bir hata oluştu: {e}", 'danger')
        return redirect(url_for('manage_server', server_name=server_name))

# =====================================================================
# SOCKET.IO OLAYLARI (Sunucu Oluşturma)
# =====================================================================
def _perform_v2_creation(data, sid, redirect_url):
    sunucu_adi = data.get('adi'); surum = data.get('surum'); port = data.get('port')
    online_mode = data.get('online_mode'); ram_gb = data.get('ram_gb', 2)
    keep_inventory = data.get('keep_inventory', False); description = data.get('description', '')
    def log_to_client(message, type='info'):
        print(message)
        socketio.emit('creation_log', {'log': message, 'type': type}, to=sid)
    try:
        log_to_client(f"[BİLGİ] '{sunucu_adi}' (V2) için istek alındı...")
        server_path = os.path.join(SERVERS_DIR, sunucu_adi)
        if os.path.exists(server_path):
            log_to_client(f"[HATA] '{sunucu_adi}' adında bir sunucu zaten mevcut!", 'error'); return
        os.makedirs(server_path)
        log_to_client(f"[BAŞARI] '{server_path}' klasörü oluşturuldu.")
        source_jar = os.path.join(SURUMLER_DIR, surum)
        dest_jar = os.path.join(server_path, 'paper.jar')
        shutil.copy(source_jar, dest_jar)
        log_to_client(f"[BAŞARI] Sunucu .jar dosyası 'paper.jar' olarak kopyalandı.")
        with open(os.path.join(server_path, 'eula.txt'), 'w') as f: f.write('eula=true\n')
        log_to_client(f"[BAŞARI] eula.txt oluşturuldu ve EULA kabul edildi.")
        with open(os.path.join(server_path, 'server.properties'), 'w') as f:
            f.write(f"server-port={port}\n"); f.write(f"online-mode={online_mode}\n")
        log_to_client(f"[BAŞARI] server.properties yapılandırıldı.")
        settings = {'ram_gb': int(ram_gb), 'gamerule_keepinventory': bool(keep_inventory), 'description': description, 'auto_backup': False}
        with open(os.path.join(server_path, 'panel_settings.json'), 'w') as f:
            json.dump(settings, f, indent=4)
        log_to_client(f"[BAŞARI] panel_settings.json oluşturuldu (RAM: {ram_gb}GB).")
        log_to_client(f"\n[BAŞARI] '{sunucu_adi}' sunucusu başarıyla oluşturuldu!", 'success')
        socketio.emit('creation_complete', {'redirect_url': redirect_url}, to=sid)
    except Exception as e:
        log_to_client(f"[KRİTİK HATA] Beklenmeyen bir hata oluştu: {str(e)}", 'error')

@socketio.on('create_server_v2')
@login_required
def handle_create_server_v2(data):
    sid = request.sid
    with app.app_context():
        redirect_url = url_for('index')
    socketio.start_background_task(target=_perform_v2_creation, data=data, sid=sid, redirect_url=redirect_url)

# =====================================================================
# SOCKET.IO OLAYLARI (Sunucu Yönetimi)
# =====================================================================

def _read_server_output(process, server_name, sid):
    """
    Arka planda çalışır, sunucunun stdout'unu okur ve istemciye gönderir.
    """
    server_path = os.path.join(SERVERS_DIR, server_name)
    log_file_path = os.path.join(server_path, 'panel.log')

    # Geliştirilmiş Regex: Farklı formatları yakalayabilir
    player_list_regex = re.compile(r".*There are \d+ of a max of \d+ players online:(.*)")

    try:
        with open(log_file_path, 'a', encoding='utf-8') as log_file:
            for line in iter(process.stdout.readline, b''):
                decoded_line = line.decode('utf-8').strip()
                print(f"[{server_name}-CONSOLE] {decoded_line}") 
                
                # Oyuncu Listesi Kontrolü
                match = player_list_regex.search(decoded_line)
                if match:
                    player_string = match.group(1).strip()
                    try:
                        if player_string:
                            player_names = [name.strip() for name in player_string.split(',')]
                            socketio.emit('update_player_list', {'server_name': server_name, 'players': player_names})
                        else:
                            socketio.emit('update_player_list', {'server_name': server_name, 'players': []})
                    except Exception as e:
                        print(f"[{server_name}] Oyuncu listesi ayrıştırma hatası: {e}")
                    continue 
                
                # Logu dosyaya yaz ve tarayıcıya gönder
                log_file.write(decoded_line + '\n')
                log_file.flush()
                socketio.emit('console_log', {'log': decoded_line, 'server_name': server_name})
                
                # 'keepInventory' mantığı
                if "Done (" in decoded_line and server_name in running_servers:
                    if running_servers[server_name].get('keep_inventory'):
                        print(f"[{server_name}] 'keepInventory' kuralı uygulanıyor...")
                        socketio.sleep(1)
                        
                        commands = [
                            "gamerule keepInventory true",
                            "execute in minecraft:the_nether run gamerule keepInventory true",
                            "execute in minecraft:the_end run gamerule keepInventory true"
                        ]
                        
                        for cmd in commands:
                            try:
                                process.stdin.write(f"{cmd}\n".encode('utf-8'))
                                process.stdin.flush()
                                socketio.emit('console_log', {'log': f"> {cmd}", 'type': 'system', 'server_name': server_name})
                                socketio.sleep(0.5)
                            except Exception as e:
                                print(f"[{server_name}] Gamerule komut hatası: {e}")
        
        process.stdout.close()
        process.wait()

    except Exception as e:
        print(f"[{server_name}] Okuma thread'inde hata: {e}")
    finally:
        print(f"[{server_name}] Sunucu işlemi sonlandı.")
        log_message = f"--- Sunucu '{server_name}' durdu veya sonlandı. ---"
        try:
            with open(log_file_path, 'a', encoding='utf-8') as log_file:
                log_file.write(log_message + '\n')
        except: pass
        
        socketio.emit('console_log', {'log': log_message, 'type': 'system', 'server_name': server_name})
        socketio.emit('update_player_list', {'server_name': server_name, 'players': []})
        
        if server_name in running_servers:
            del running_servers[server_name]
            socketio.emit('server_status_changed', {'name': server_name, 'status': 'inactive'})

@socketio.on('request_log_history')
@login_required
def handle_request_log_history(data):
    server_name = data.get('name'); sid = request.sid
    if not server_name: return
    log_file_path = os.path.join(SERVERS_DIR, server_name, 'panel.log')
    if os.path.exists(log_file_path):
        try:
            with open(log_file_path, 'r', encoding='utf-8') as f:
                history = deque(f, 100) 
            socketio.emit('console_log', {'log': '--- Önceki logların son 100 satırı ---', 'type': 'system', 'server_name': server_name}, to=sid)
            for line in history:
                socketio.emit('console_log', {'log': line.strip(), 'server_name': server_name}, to=sid)
            socketio.emit('console_log', {'log': '--- Canlı loglar başlıyor ---', 'type': 'system', 'server_name': server_name}, to=sid)
        except Exception as e:
            print(f"[{server_name}] Log tarihçesi okuma hatası: {e}")
            socketio.emit('console_log', {'log': f"[HATA] Log tarihçesi okunamadı: {e}", 'type': 'error', 'server_name': server_name}, to=sid)
    else:
        socketio.emit('console_log', {'log': '--- Henüz log tarihçesi bulunmuyor. ---', 'type': 'system', 'server_name': server_name}, to=sid)

@socketio.on('start_server')
@login_required
def handle_start_server(data):
    server_name = data.get('name'); sid = request.sid
    if server_name in running_servers:
        socketio.emit('console_log', {'log': f"'{server_name}' sunucusu zaten çalışıyor!", 'type': 'error', 'server_name': server_name}, to=sid); return
    server_path = os.path.join(SERVERS_DIR, server_name); jar_path = os.path.join(server_path, 'paper.jar')
    settings_path = os.path.join(server_path, 'panel_settings.json')
    if not os.path.exists(jar_path):
        socketio.emit('console_log', {'log': f"[HATA] '{server_name}' için paper.jar bulunamadı.", 'type': 'error', 'server_name': server_name}, to=sid); return
    ram_gb = 2; keep_inventory = False
    try:
        with open(settings_path, 'r') as f:
            settings = json.load(f); ram_gb = settings.get('ram_gb', 2); keep_inventory = settings.get('gamerule_keepinventory', False)
        print(f"[{server_name}] {ram_gb}GB RAM ile başlatılıyor...")
    except Exception as e:
        print(f"[{server_name}] panel_settings.json okunamadı, varsayılan RAM (2GB) kullanılıyor. Hata: {e}")
    try:
        ram_str = f"{ram_gb}G"
        process = subprocess.Popen(
            ['java', f'-Xmx{ram_str}', f'-Xms{ram_str}', '-jar', 'paper.jar', '--nogui'],
            cwd=server_path, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        socketio.emit('console_log', {'log': f"--- '{server_name}' ({ram_str} RAM) sunucusu başlatılıyor... ---", 'type': 'system', 'server_name': server_name}, to=sid)
        reader_thread = socketio.start_background_task(target=_read_server_output, process=process, server_name=server_name, sid=sid)
        running_servers[server_name] = {'process': process, 'reader_thread': reader_thread, 'keep_inventory': keep_inventory}
        socketio.emit('server_status_changed', {'name': server_name, 'status': 'active'})
    except Exception as e:
        socketio.emit('console_log', {'log': f"[HATA] Sunucu başlatılamadı: {e}", 'type': 'error', 'server_name': server_name}, to=sid)

@socketio.on('send_command')
@login_required
def handle_send_command(data):
    server_name = data.get('name'); command = data.get('command')
    if server_name in running_servers:
        try:
            process = running_servers[server_name]['process']
            process.stdin.write(f"{command}\n".encode('utf-8'))
            process.stdin.flush()
        except Exception as e:
            print(f"[{server_name}] Komut gönderme hatası: {e}")
            socketio.emit('console_log', {'log': f"[HATA] Komut gönderilemedi: {e}", 'type': 'error', 'server_name': server_name}, to=request.sid)
    else:
        socketio.emit('console_log', {'log': f"'{server_name}' sunucusu çalışmıyor.", 'type': 'error'}, to=request.sid)

@socketio.on('stop_server')
@login_required
def handle_stop_server(data):
    server_name = data.get('name')
    if server_name in running_servers:
        socketio.emit('console_log', {'log': f"--- '{server_name}' sunucusuna 'stop' komutu gönderiliyor... ---", 'type': 'system', 'server_name': server_name}, to=request.sid)
        try:
            process = running_servers[server_name]['process']
            process.stdin.write("stop\n".encode('utf-8'))
            process.stdin.flush()
        except Exception as e:
            print(f"[{server_name}] Stop komutu gönderme hatası: {e}")
            socketio.emit('console_log', {'log': f"[HATA] Stop komutu gönderilemedi: {e}", 'type': 'error', 'server_name': server_name}, to=request.sid)
    else:
        socketio.emit('console_log', {'log': f"'{server_name}' sunucusu zaten çalışmıyor.", 'type': 'error'}, to=request.sid)

@socketio.on('backup_now')
@login_required
def handle_backup_now(data):
    server_name = data.get('name')
    if not server_name: return
    sid = request.sid
    socketio.start_background_task(target=_perform_backup, server_name=server_name, sid=sid)

def _perform_backup(server_name, sid):
    def log_to_client(message, type='info'):
        print(message)
        socketio.emit('action_log', {'log': message, 'type': type}, to=sid)
    try:
        server_path = os.path.join(SERVERS_DIR, server_name)
        if not os.path.isdir(server_path):
            log_to_client(f"[HATA] '{server_name}' sunucu klasörü bulunamadı.", 'error'); return
        log_to_client(f"[BİLGİ] '{server_name}' için tam yedekleme başlıyor...")
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        backup_filename = f"{server_name}_{timestamp}"
        backup_path_base = os.path.join(BACKUPS_DIR, backup_filename)
        final_zip_path = shutil.make_archive(backup_path_base, 'zip', server_path)
        log_to_client(f"[BAŞARI] Yedekleme tamamlandı!", 'success')
        log_to_client(f"-> Dosya: {os.path.basename(final_zip_path)}")
        log_to_client(f"-> Konum: {BACKUPS_DIR}")
    except Exception as e:
        log_to_client(f"[KRİTİK HATA] Yedekleme başarısız: {str(e)}", 'error')

# =====================================================================
# GLOBAL OYUNCU LİSTESİ SORGULAYICISI
# =====================================================================

def player_list_poller():
    """
    Her 10 saniyede bir, çalışan tüm sunuculara '/list' komutu gönderir.
    """
    print(">>> Global Oyuncu Listesi Sorgulayıcısı başlatıldı...")
    while True:
        try:
            active_servers = list(running_servers.keys())
            
            for server_name in active_servers:
                if server_name in running_servers: 
                    print(f"[{server_name}] /list komutu gönderiliyor...")
                    process = running_servers[server_name]['process']
                    try:
                        if process.poll() is None:
                            process.stdin.write("list\n".encode('utf-8'))
                            process.stdin.flush()
                        else:
                            print(f"[{server_name}] '/list' gönderilemedi (işlem sonlanmış).")
                    except (BrokenPipeError, OSError, ValueError) as e: 
                         print(f"[{server_name}] '/list' gönderilemedi (muhtemelen kapandı): {e}")
                         pass 
            
            socketio.sleep(10) 
            
        except Exception as e:
            print(f"[PLAYER_POLLER_HATA] {e}")
            socketio.sleep(10)

# --- Başlangıç ---
if __name__ == '__main__':
    print(f"Panel V2 'http://<sunucunuzun_IP_adresi>:5000' adresinde başlatılıyor...")
    
    # Global sorgulayıcıyı başlat
    socketio.start_background_task(target=player_list_poller)
    
    # Ana uygulamayı çalıştır
    socketio.run(app, host='0.0.0.0', port=5012, debug=True)