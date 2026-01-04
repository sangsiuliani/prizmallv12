import requests
import time
import random
import logging
from typing import List, Dict, Optional, Tuple
import sys
import os
import json
from urllib.parse import urlparse
import asyncio
import threading
from datetime import datetime
from collections import defaultdict
import html
import signal

# Telegram imports
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (Application, CommandHandler, MessageHandler,
                          CallbackQueryHandler, ContextTypes, filters)
from telegram.constants import ParseMode

KEEP_ALIVE_INTERVAL = int(os.environ.get("KEEP_ALIVE_INTERVAL", "300"))  # 5 menit default

# ====================== SETUP LOGGING ======================
def setup_logging():
    """Setup logging yang clean"""
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)

    for handler in logger.handlers[:]:
        logger.removeHandler(handler)

    console_handler = logging.StreamHandler(sys.stdout)
    console_format = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')
    console_handler.setFormatter(console_format)

    file_handler = logging.FileHandler('vote_bot.log', encoding='utf-8')
    file_format = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S')
    file_handler.setFormatter(file_format)

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)

    return logger

logger = setup_logging()

# ====================== KEEP ALIVE WORKER ======================
class KeepAliveWorker:
    """Worker untuk menjaga bot tetap hidup di Koyeb"""
    
    def __init__(self):
        self.running = True
        self.interval = KEEP_ALIVE_INTERVAL
        
    def keep_alive(self):
        """Kirim heartbeat secara berkala"""
        while self.running:
            current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            logger.info(f"🫀 Heartbeat - Bot masih hidup ({current_time})")
            
            # Cek file storage juga
            try:
                storage = DataStorage()
                global_config = storage.load_global_config()
                user_configs = storage.load_all_user_configs()
                total_users = len(user_configs)
                logger.info(f"📊 Status: {total_users} users, Global config loaded")
            except Exception as e:
                logger.error(f"Error cek status: {e}")
                
            time.sleep(self.interval)
    
    def start(self):
        """Mulai worker"""
        thread = threading.Thread(target=self.keep_alive, daemon=True)
        thread.start()
        logger.info(f"🫀 Keep-alive worker started (interval: {self.interval}s)")
        return thread
    
    def stop(self):
        """Stop worker"""
        self.running = False
        logger.info("🫀 Keep-alive worker stopped")

# ====================== SIGNAL HANDLER ======================
def setup_signal_handlers():
    """Setup handler untuk signal graceful shutdown"""
    def signal_handler(signum, frame):
        logger.info(f"🛑 Received signal {signum}, shutting down gracefully...")
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

def escape_markdown(text: str) -> str:
    """Escape special Markdown characters to prevent parsing errors"""
    if not text:
        return text
    escape_chars = [
        '_', '*', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|',
        '{', '}', '.', '!'
    ]
    for char in escape_chars:
        text = str(text).replace(char, '\\' + char)
    return text

# ====================== DATA STORAGE ======================
class DataStorage:
    """Class untuk menyimpan data akun dan konfigurasi"""

    def __init__(self):
        self.primary_accounts_file = "accounts.json"
        self.additional_files = ["accounts1.json", "accounts2.json"]
        self.user_configs_file = "user_configs.json"  # File baru untuk config per user
        self.global_config_file = "global_config.json"  # File untuk config global
        self.proxies_file = "proxies.txt"
        self.max_accounts_per_file = 500
        self._ensure_files()

    def _ensure_files(self):
        """Pastikan file-file exist"""
        default_data = {
            "accounts": {},
            "statistics": {
                "total_votes_all_time": 0,
                "active_users": 0,
                "total_accounts": 0,
                "last_vote_time": None
            }
        }
        
        # File akun
        for file_path in [self.primary_accounts_file] + self.additional_files:
            if not os.path.exists(file_path):
                with open(file_path, 'w') as f:
                    json.dump(default_data, f, indent=2)

        # File config per user
        if not os.path.exists(self.user_configs_file):
            with open(self.user_configs_file, 'w') as f:
                json.dump({}, f, indent=2)

        # File config global
        if not os.path.exists(self.global_config_file):
            with open(self.global_config_file, 'w') as f:
                json.dump(
                    {
                        "max_votes_per_account": 6,
                        "delay_between_votes": 2,
                        "delay_between_accounts": 5,
                        "use_proxies": True,
                        "retry_on_failure": True,
                        "max_retries": 3,
                        "admin_user_ids": [],
                        "auto_restart": False,
                        "timeout_seconds": 30,
                        "ad_watching": True
                    },
                    f,
                    indent=2)

        if not os.path.exists(self.proxies_file):
            with open(self.proxies_file, 'w') as f:
                f.write(
                    "# Format proxy (HTTP/HTTPS/SOCKS5)\n# http://username:password@ip:port\n\n"
                )

    def _get_all_files(self):
        return [self.primary_accounts_file] + self.additional_files

    # ================ USER CONFIG METHODS ================
    def load_user_config(self, user_id: str) -> Dict:
        """Load konfigurasi spesifik user"""
        try:
            with open(self.user_configs_file, 'r') as f:
                all_configs = json.load(f)
                user_config = all_configs.get(user_id, {})
                
                # Default config untuk user baru
                if not user_config:
                    user_config = {
                        "vote_id": "712",
                        "nominee_id": "784",
                        "last_updated": datetime.now().isoformat()
                    }
                    all_configs[user_id] = user_config
                    self.save_all_user_configs(all_configs)
                
                return user_config
        except:
            return {"vote_id": "712", "nominee_id": "784"}

    def load_all_user_configs(self) -> Dict:
        """Load semua config user"""
        try:
            with open(self.user_configs_file, 'r') as f:
                return json.load(f)
        except:
            return {}

    def save_user_config(self, user_id: str, config: Dict):
        """Simpan konfigurasi user"""
        try:
            with open(self.user_configs_file, 'r') as f:
                all_configs = json.load(f)
            
            all_configs[user_id] = config
            all_configs[user_id]["last_updated"] = datetime.now().isoformat()
            
            with open(self.user_configs_file, 'w') as f:
                json.dump(all_configs, f, indent=2)
            return True
        except Exception as e:
            logger.error(f"Error saving user config: {e}")
            return False

    def save_all_user_configs(self, all_configs: Dict):
        """Simpan semua config user sekaligus"""
        try:
            with open(self.user_configs_file, 'w') as f:
                json.dump(all_configs, f, indent=2)
            return True
        except:
            return False

    def update_user_config_value(self, user_id: str, key: str, value: str):
        """Update satu nilai konfigurasi user"""
        config = self.load_user_config(user_id)
        config[key] = value
        return self.save_user_config(user_id, config)

    def get_user_vote_info(self, user_id: str) -> Tuple[str, str]:
        """Dapatkan vote_id dan nominee_id user"""
        user_config = self.load_user_config(user_id)
        vote_id = user_config.get("vote_id", "712")
        nominee_id = user_config.get("nominee_id", "784")
        return vote_id, nominee_id

    # ================ GLOBAL CONFIG METHODS ================
    def load_global_config(self) -> Dict:
        """Load konfigurasi global (untuk semua user)"""
        try:
            with open(self.global_config_file, 'r') as f:
                return json.load(f)
        except:
            return {}

    def save_global_config(self, config: Dict):
        """Simpan konfigurasi global"""
        try:
            with open(self.global_config_file, 'w') as f:
                json.dump(config, f, indent=2)
            return True
        except:
            return False

    def update_global_config_value(self, key: str, value: str):
        """Update satu nilai konfigurasi global"""
        config = self.load_global_config()
        config[key] = value
        return self.save_global_config(config)

    # ================ ACCOUNT METHODS ================
    def load_accounts(self) -> Dict:
        """Load semua akun dari semua file"""
        all_accounts = {}
        for file_path in self._get_all_files():
            try:
                with open(file_path, 'r') as f:
                    data = json.load(f)
                    file_accounts = data.get("accounts", {})
                    for user_id, user_data in file_accounts.items():
                        if user_id not in all_accounts:
                            all_accounts[user_id] = {}
                        all_accounts[user_id].update(user_data)
            except Exception as e:
                logger.error(f"Error loading {file_path}: {e}")
        return all_accounts

    def _save_to_file(self, file_path: str, accounts_to_save: Dict, total_stats: Dict = None):
        """Helper untuk simpan ke file spesifik"""
        try:
            with open(file_path, 'r') as f:
                data = json.load(f)
            
            data["accounts"] = accounts_to_save
            
            if total_stats:
                data["statistics"].update(total_stats)
            
            # Update file-specific count
            data["statistics"]["total_accounts"] = sum(len(accs) for accs in accounts_to_save.values())
            data["statistics"]["active_users"] = len(accounts_to_save)

            with open(file_path, 'w') as f:
                json.dump(data, f, indent=2)
            return True
        except Exception as e:
            logger.error(f"Error saving to {file_path}: {e}")
            return False

    def save_accounts(self, accounts: Dict):
        """Simpan akun dengan mendistribusikannya ke beberapa file"""
        # Flatten accounts for distribution
        flattened = []
        for user_id, user_accs in accounts.items():
            for alias, acc_data in user_accs.items():
                flattened.append((user_id, alias, acc_data))
        
        files = self._get_all_files()
        chunk_size = self.max_accounts_per_file
        
        # Calculate global stats (needed for primary file)
        total_accounts_count = len(flattened)
        active_users_count = len(accounts)
        
        success = True
        for i, file_path in enumerate(files):
            start_idx = i * chunk_size
            end_idx = start_idx + chunk_size
            chunk = flattened[start_idx:end_idx]
            
            # Rebuild structure for this chunk
            chunk_data = {}
            for user_id, alias, acc_data in chunk:
                if user_id not in chunk_data:
                    chunk_data[user_id] = {}
                chunk_data[user_id][alias] = acc_data
            
            # Primary file gets updated global stats
            if i == 0:
                stats = {"total_accounts": total_accounts_count, "active_users": active_users_count}
                if not self._save_to_file(file_path, chunk_data, stats):
                    success = False
            else:
                if not self._save_to_file(file_path, chunk_data):
                    success = False
                    
        return success

    def add_account(self,
                    user_id: str,
                    alias: str,
                    token: str,
                    device_id: str = "",
                    nickname: str = ""):
        """Tambah akun baru"""
        accounts = self.load_accounts()

        if user_id not in accounts:
            accounts[user_id] = {}

        accounts[user_id][alias] = {
            "token": token,
            "device_id": device_id,
            "alias": alias,
            "added_time": datetime.now().isoformat(),
            "total_votes": 0,
            "last_used": None,
            "is_active": True,
            "nickname": nickname
        }

        return self.save_accounts(accounts)

    def bulk_import_accounts(self,
                             user_id: str,
                             tokens: List[str],
                             start_number: int = 1) -> Dict:
        """Import banyak akun sekaligus dari list tokens"""
        accounts = self.load_accounts()

        if user_id not in accounts:
            accounts[user_id] = {}

        imported = []
        failed = []
        existing_count = len(accounts[user_id])

        for i, token in enumerate(tokens, start_number):
            # Buat alias otomatis
            alias = f"akun_{existing_count + i:03d}"

            # Cek jika token sudah ada
            token_exists = False
            for existing_acc in accounts[user_id].values():
                if existing_acc["token"] == token:
                    token_exists = True
                    failed.append(
                        f"Token {i} sudah ada (alias: {existing_acc['alias']})"
                    )
                    break

            if token_exists:
                continue

            accounts[user_id][alias] = {
                "token": token.strip(),
                "device_id": "",
                "alias": alias,
                "added_time": datetime.now().isoformat(),
                "total_votes": 0,
                "last_used": None,
                "is_active": True,
                "nickname": f"User_{existing_count + i:03d}"
            }
            imported.append(alias)

        if imported:
            self.save_accounts(accounts)

        return {
            "imported": imported,
            "failed": failed,
            "total_imported": len(imported),
            "total_failed": len(failed)
        }

    def import_from_txt_file(self, user_id: str, file_path: str) -> Dict:
        """Import akun dari file txt"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()

            tokens = []
            for line in lines:
                line = line.strip()
                if line and not line.startswith('#'):
                    # Asumsi format: token saja
                    tokens.append(line)

            return self.bulk_import_accounts(user_id, tokens)

        except Exception as e:
            return {
                "imported": [],
                "failed": [f"Error membaca file: {str(e)}"],
                "total_imported": 0,
                "total_failed": 1
            }

    def remove_account(self, user_id: str, alias: str):
        """Hapus akun"""
        accounts = self.load_accounts()

        if user_id in accounts and alias in accounts[user_id]:
            del accounts[user_id][alias]
            return self.save_accounts(accounts)

        return False

    def remove_multiple_accounts(self, user_id: str, aliases: List[str]):
        """Hapus multiple akun sekaligus"""
        accounts = self.load_accounts()

        if user_id not in accounts:
            return 0

        removed_count = 0
        for alias in aliases:
            if alias in accounts[user_id]:
                del accounts[user_id][alias]
                removed_count += 1

        if removed_count > 0:
            self.save_accounts(accounts)

        return removed_count

    def get_user_accounts(self, user_id: str) -> Dict:
        """Dapatkan semua akun milik user"""
        accounts = self.load_accounts()
        return accounts.get(user_id, {})

    def update_account_stats(self, user_id: str, alias: str, votes: int = 1):
        """Update statistik akun"""
        accounts = self.load_accounts()

        if user_id in accounts and alias in accounts[user_id]:
            accounts[user_id][alias]["total_votes"] += votes
            accounts[user_id][alias]["last_used"] = datetime.now().isoformat()

            # Update global stats in primary file
            try:
                with open(self.primary_accounts_file, 'r') as f:
                    full_data = json.load(f)

                full_data["statistics"]["total_votes_all_time"] += votes
                full_data["statistics"]["last_vote_time"] = datetime.now().isoformat()

                with open(self.primary_accounts_file, 'w') as f:
                    json.dump(full_data, f, indent=2)
            except:
                pass

            return self.save_accounts(accounts)

        return False

    def update_account_nickname(self, user_id: str, alias: str, nickname: str):
        """Update nickname akun"""
        accounts = self.load_accounts()

        if user_id in accounts and alias in accounts[user_id]:
            accounts[user_id][alias]["nickname"] = nickname
            return self.save_accounts(accounts)

        return False

    def load_proxies(self) -> List[str]:
        """Load proxy list"""
        try:
            with open(self.proxies_file, 'r') as f:
                return [
                    line.strip() for line in f
                    if line.strip() and not line.startswith('#')
                ]
        except:
            return []

# ====================== PRIZM CLASSES ======================
class PrizmAccount:
    """Kelas untuk menyimpan data satu akun dengan proxy support"""

    def __init__(self,
                 token: str,
                 device_id: str = None,
                 alias: str = None,
                 proxy: str = None):
        self.token = token.strip()
        self.device_id = device_id.strip() if device_id else None
        self.alias = alias.strip() if alias else f"account_{random.randint(1000,9999)}"
        self.proxy = proxy.strip() if proxy else None
        self.session = requests.Session()
        self._setup_session()
        self.is_valid = False
        self.user_info = None
        self.attempts = 0
        self.failed_requests = 0
        self.last_request_time = 0
        self.timeout_count = 0
        self.proxies_tried = []

    def _setup_session(self, use_proxy: bool = False):
        """Setup session dengan atau tanpa proxy"""
        self.session = requests.Session()

        if use_proxy and self.proxy:
            proxy_dict = {'http': self.proxy, 'https': self.proxy}
            self.session.proxies.update(proxy_dict)
        else:
            self.session.proxies.clear()

        self.headers = {
            'accept': 'application/json, text/plain, */*',
            'accept-encoding': 'gzip, deflate, br',
            'accept-language': 'en-US,en;q=0.9',
            'origin': 'https://global.prizm.co.kr',
            'referer': 'https://global.prizm.co.kr/',
            'user-agent': self._get_random_user_agent(),
            'x-prizm-channel': 'MWEB',
            'x-prizm-language': 'en',
            'x-prizm-device-id': self.device_id or f"device_{random.randint(100000,999999)}",
            'x-prizm-token': self.token,
        }
        self.session.headers.update(self.headers)

        adapter = requests.adapters.HTTPAdapter(max_retries=2,
                                                pool_connections=10,
                                                pool_maxsize=10,
                                                pool_block=False)
        self.session.mount('http://', adapter)
        self.session.mount('https://', adapter)

        self.session.timeout = (10, 30)

    def _get_random_user_agent(self):
        """Generate random user agent"""
        user_agents = [
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0',
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1',
            'Mozilla/5.0 (Linux; Android 13; SM-S901B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/112.0.0.0 Mobile Safari/537.36',
        ]
        return random.choice(user_agents)

    def _mask_proxy_for_log(self, proxy: str) -> str:
        """Mask proxy password untuk keamanan log"""
        if not proxy:
            return "No Proxy"

        try:
            parsed = urlparse(proxy)
            if parsed.username and parsed.password:
                return f"{parsed.scheme}://{parsed.username}:****@{parsed.hostname}:{parsed.port}"
            elif parsed.username:
                return f"{parsed.scheme}://{parsed.username}@@{parsed.hostname}:{parsed.port}"
            else:
                return f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"
        except:
            return "Invalid Proxy Format"

    def verify(self) -> Tuple[bool, str]:
        """Verifikasi token dan ambil nickname"""
        try:
            url = "https://g-api.prizm.co.kr/v1/user"
            self._setup_session(use_proxy=False)
            response = self.session.get(url, timeout=10)

            if response.status_code == 200:
                self.user_info = response.json()
                self.is_valid = True
                nickname = self.user_info.get('nickname', 'Unknown')
                return True, nickname
            else:
                return False, f"Error {response.status_code}"

        except requests.exceptions.Timeout:
            self.timeout_count += 1
            return False, "Timeout"
        except Exception as e:
            return False, str(e)[:50]

class PrizmVoteWorker:
    """Worker untuk menangani voting per akun - DIPERBAIKI"""

    def __init__(self, account: PrizmAccount):
        self.account = account
        self.base_url = "https://g-api.prizm.co.kr"
        self.event_log_url = "https://g-event-logs.prizm.co.kr/event"

    def _make_request_with_retry(self, method: str, url: str,
                                 **kwargs) -> Optional[requests.Response]:
        """Helper untuk membuat request dengan retry logic"""
        max_retries = 2
        retry_delay = 3

        for attempt in range(max_retries):
            try:
                time_since_last = time.time() - self.account.last_request_time
                if time_since_last < 1:
                    time.sleep(1 - time_since_last)

                self.account.last_request_time = time.time()
                timeout = kwargs.pop('timeout', (10, 30))

                if method.lower() == 'get':
                    response = self.account.session.get(url, timeout=timeout, **kwargs)
                elif method.lower() == 'post':
                    response = self.account.session.post(url, timeout=timeout, **kwargs)
                else:
                    raise ValueError(f"Unsupported method: {method}")

                return response

            except requests.exceptions.Timeout:
                self.account.timeout_count += 1
                if attempt < max_retries - 1:
                    time.sleep(retry_delay * (attempt + 1))
                    continue
                else:
                    return None
            except:
                return None

        return None

    def check_vote_status(self, vote_id: str) -> Optional[Dict]:
        """Cek status voting"""
        try:
            url = f"{self.base_url}/v1/vote/{vote_id}/suffrage"
            response = self._make_request_with_retry('get', url)

            if response and response.status_code == 200:
                return response.json()
        except:
            pass
        return None

    def get_ad(self, vote_id: str, nominee_id: str) -> Tuple[bool, Optional[Dict]]:
        """Ambil data iklan - fungsi baru"""
        try:
            url = f"{self.base_url}/v1/vote/{vote_id}/ad"
            params = {'nomineeId': nominee_id}
            response = self._make_request_with_retry('get', url, params=params)

            if response:
                if response.status_code == 200:
                    return True, response.json()
                elif response.status_code == 404:
                    return True, None
        except Exception as e:
            logger.error(f"Error ambil iklan: {str(e)[:50]}")
        return False, None

    def send_event_log(self, event_name: str) -> bool:
        """Kirim log event"""
        try:
            payload = [{
                "name": event_name,
                "eventTime": int(time.time() * 1000)
            }]
            headers = self.account.headers.copy()
            headers['content-type'] = 'application/json;charset=UTF-8'

            response = self._make_request_with_retry('post',
                                                     self.event_log_url,
                                                     json=payload,
                                                     headers=headers)
            if response and response.status_code == 200:
                return True
        except:
            pass
        return False

    def confirm_ad_watching(self, vote_id: str, ad_data: Dict) -> bool:
        """Konfirmasi tontonan iklan"""
        try:
            ad_id = ad_data.get('id')
            ad_key = ad_data.get('key')
            if not ad_id or not ad_key:
                return False

            url = f"{self.base_url}/v1/vote/{vote_id}/ad/{ad_id}/watching"
            payload = {"key": ad_key}
            headers = self.account.headers.copy()
            headers['content-type'] = 'application/json;charset=UTF-8'

            response = self._make_request_with_retry('post', url, json=payload, headers=headers)
            return response and response.status_code == 200
        except:
            return False

    def process_ad(self, vote_id: str, nominee_id: str) -> bool:
        """Proses lengkap menonton iklan"""
        success, ad_data = self.get_ad(vote_id, nominee_id)
        if not success:
            return False

        self.send_event_log("contents.view_vote_ad")

        # Simulasi menonton
        watch_time = 8
        logger.info(f"Menonton iklan ({watch_time}s)...")
        time.sleep(watch_time)

        self.send_event_log("contents.complete_vote_ad_play")

        if ad_data:
            self.confirm_ad_watching(vote_id, ad_data)

        time.sleep(random.uniform(1, 2))
        return True

    def claim_share_benefit(self, vote_id: str) -> bool:
        """Klaim benefit share"""
        try:
            self.send_event_log("contents.tab_vote_share")
            time.sleep(random.uniform(1, 2))

            url = f"{self.base_url}/v1/vote/{vote_id}/benefit"
            payload = {"benefitType": "SHARE"}
            headers = self.account.headers.copy()
            headers['content-type'] = 'application/json;charset=UTF-8'

            response = self._make_request_with_retry('post', url, json=payload, headers=headers)
            if response and response.status_code == 200:
                logger.info("Benefit share berhasil diklaim")
                return True
        except Exception as e:
            logger.error(f"Error klaim share: {str(e)[:50]}")
        return False

    def vote_once(self, vote_id: str, nominee_id: str, watch_ad: bool = True) -> Tuple[bool, Optional[Dict]]:
        """Lakukan satu kali voting - DIPERBAIKI"""
        try:
            # 1. Cek status
            status = self.check_vote_status(vote_id)
            if not status:
                return False, {"error": "failed_check_status"}

            used = status.get('usedVoteCount', 0)
            allowed = status.get('allowedVoteCount', 0)

            if used >= allowed:
                return False, {
                    "status": "kuota_habis",
                    "used": used,
                    "allowed": allowed
                }

            # 2. Proses iklan jika perlu (HANYA jika watch_ad=True)
            if watch_ad and not status.get('isAdWatched', False):
                logger.info("Memulai proses iklan...")
                if not self.process_ad(vote_id, nominee_id):
                    time.sleep(random.uniform(2, 3))

            # 3. Voting
            url = f"{self.base_url}/v1/vote/{vote_id}/nominee/{nominee_id}"
            response = self._make_request_with_retry('post', url)

            if response and response.status_code == 200:
                result = response.json()
                return True, result
            elif response:
                return False, {"error": f"http_{response.status_code}"}
            else:
                return False, {"error": "no_response"}

        except Exception as e:
            return False, {"error": str(e)}

# ====================== TELEGRAM BOT ======================
class TelegramBotManager:
    """Manager untuk Telegram Bot - DIPERBAIKI untuk multi-user dan event loop"""

    def __init__(self, token: str):
        self.token = token
        self.application = None
        self.voting_thread = None
        # PERBAIKAN: ganti is_voting dengan dictionary untuk track per user
        self.user_voting_status = {}  # {user_id: True/False}
        self.storage = DataStorage()
        self.current_results = {}
        self.vote_counts = defaultdict(int)
        self.active_vote_tasks = {}
        self.waiting_for_bulk = {}
        self.waiting_for_remove = {}  # Menyimpan user yang sedang menunggu input remove
        self.waiting_for_config = {}  # Menyimpan user yang sedang mengatur config
        self.pending_removals = {}  # Menyimpan data penghapusan sementara

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /start"""
        user = update.effective_user
        user_id = str(user.id)
        
        # Initialize config untuk user baru
        self.storage.load_user_config(user_id)
        
        await update.message.reply_text(
            "🤖 *Prizm Auto Voting Bot*\n\n"
            "📝 *Perintah yang tersedia:*\n"
            "/bulk - Tambah Akun Baru\n"
            "/import - Import dari file\n"
            "/list - Lihat akun Anda\n"
            "/remove - Hapus akun\n"
            "/verify - Verifikasi semua akun\n"
            "/vote - Mulai voting\n"
            "/stop - Stop voting\n"
            "/stats - Lihat statistik\n"
            "/config - Konfigurasi Anda\n"
            "/setvote - Set Vote ID & Nominee ID Anda\n"
            "/globalconfig - Konfigurasi Global (Admin)\n"
            "/help - Bantuan\n\n"
            "Gunakan /help untuk detail lebih lanjut.",
            parse_mode=ParseMode.MARKDOWN)

    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /help"""
        help_text = """
📚 *BANTUAN PRIZM VOTE BOT*

📝 *CARA MENAMBAH AKUN:*

2️⃣ *Tambah Akun Baru:*
   • Kirim perintah `/bulk`
   • Kirim list token (satu per baris)
   • Akan dibuat alias otomatis

3️⃣ *Import dari File:*
   • Kirim perintah `/import`
   • Upload file `accounts.txt`
   • Format: satu token per baris

🎯 *PERINTAH LAIN:*
• `/list` - Lihat semua akun
• `/remove` - Hapus akun
• `/verify` - Verifikasi semua akun
• `/vote` - Mulai voting
• `/stats` - Statistik

⚙️ *KONFIGURASI:*
• `/config` - Lihat konfigurasi Anda
• `/setvote` - Atur Vote ID & Nominee ID Anda
• `/globalconfig` - Konfigurasi global (hanya admin)

📊 *FITUR BARU:*
• Setiap user punya config sendiri
• Tidak saling bentrok dengan user lain
• Voting menggunakan config masing-masing
"""
        await update.message.reply_text(help_text, parse_mode=ParseMode.MARKDOWN)

    async def add_account(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /add"""
        await update.message.reply_text(
            "📝 *TAMBAH AKUN BARU*\n\n"
            "Kirim data akun dengan format:\n"
            "`alias|token|device_id`\n\n"
            "Contoh:\n"
            "`akun_saya|eyJhbGciOi...|device_123`\n\n"
            "*Note:* device_id bisa dikosongkan\n"
            "Contoh: `akun2|token_saja|`",
            parse_mode=ParseMode.MARKDOWN)

    async def bulk_import(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /bulk - import banyak akun"""
        user_id = str(update.effective_user.id)

        await update.message.reply_text(
            "📥 *IMPORT BANYAK AKUN*\n\n"
            "Kirim list token (satu token per baris):\n\n"
            "Contoh:\n"
            "```\n"
            "eyJhbGciOiJIUzUxMiJ9...\n"
            "eyJhbGciOiJIUzI1NiIs...\n"
            "eyJhbGciOiJIUzM4NCJ9...\n"
            "```\n\n"
            "Bot akan membuat alias otomatis: akun_001, akun_002, dst.\n"
            "Device ID akan dikosongkan.\n\n"
            "*PERBAIKAN BARU:* Token akan diverifikasi dulu sebelum disimpan!",
            parse_mode=ParseMode.MARKDOWN)

        # Tandai user sedang menunggu input bulk
        self.waiting_for_bulk[user_id] = True

    async def import_from_file(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /import - import dari file"""
        await update.message.reply_text(
            "📁 *IMPORT DARI FILE*\n\n"
            "Upload file `accounts.txt` berisi token.\n"
            "Format file: satu token per baris.\n\n"
            "Contoh isi file:\n"
            "```\n"
            "eyJhbGciOiJIUzUxMiJ9...\n"
            "eyJhbGciOiJIUzI1NiIs...\n"
            "eyJhbGciOiJIUzM4NCJ9...\n"
            "```\n\n"
            "*PERBAIKAN BARU:* Token akan diverifikasi dulu sebelum disimpan!",
            parse_mode=ParseMode.MARKDOWN)

    async def remove_account(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /remove - hapus akun"""
        user_id = str(update.effective_user.id)
        accounts = self.storage.get_user_accounts(user_id)

        if not accounts:
            await update.message.reply_text("📭 Anda belum memiliki akun yang bisa dihapus.")
            return

        # Tampilkan daftar akun dengan checkbox
        message = "🗑️ *HAPUS AKUN*\n\n"
        message += "Pilih akun yang ingin dihapus (kirim nomor atau alias):\n\n"

        accounts_list = list(accounts.items())
        for i, (alias, data) in enumerate(accounts_list, 1):
            nickname = data.get('nickname', 'Unknown')
            message += f"{i}. {escape_markdown(alias)} - {escape_markdown(nickname)}\n"

        message += "\nCara menghapus:\n"
        message += "• Kirim nomor: `1` (hapus akun 1)\n"
        message += "• Kirim alias: `akun_001` (hapus akun tertentu)\n"
        message += "• Kirim multiple: `1,3,5` atau `akun_001,akun_003`\n"
        message += "• Kirim `all` untuk hapus semua akun Anda\n"
        message += "• Kirim `cancel` untuk batal"

        await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)
        self.waiting_for_remove[user_id] = True

    async def handle_remove_input(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle input untuk menghapus akun - DIPERBAIKI: Tombol lebih sederhana"""
        user_id = str(update.effective_user.id)

        if user_id not in self.waiting_for_remove or not self.waiting_for_remove[user_id]:
            return

        text = update.message.text.strip()
        accounts = self.storage.get_user_accounts(user_id)
        accounts_list = list(accounts.items())

        if text.lower() == 'cancel':
            await update.message.reply_text("❌ Penghapusan dibatalkan.")
            self.waiting_for_remove[user_id] = False
            return

        # Parse input
        aliases_to_remove = []

        # Cek jika input adalah angka (1,2,3) atau alias
        if ',' in text:
            parts = text.split(',')
            for part in parts:
                part = part.strip()
                if part.isdigit():
                    idx = int(part) - 1
                    if 0 <= idx < len(accounts_list):
                        aliases_to_remove.append(accounts_list[idx][0])
                elif part in accounts:
                    aliases_to_remove.append(part)
        elif text.isdigit():
            idx = int(text) - 1
            if 0 <= idx < len(accounts_list):
                aliases_to_remove.append(accounts_list[idx][0])
            else:
                await update.message.reply_text(f"❌ Nomor {text} tidak valid!")
                return
        elif text in accounts:
            aliases_to_remove.append(text)
        elif text.lower() == 'all':
            # Hapus SEMUA akun user
            keyboard = [[
                InlineKeyboardButton("✅ Ya, Hapus Semua Akun", callback_data="remove_all_user_confirm"),
                InlineKeyboardButton("❌ Batal", callback_data="remove_cancel")
            ]]
            reply_markup = InlineKeyboardMarkup(keyboard)

            await update.message.reply_text(
                f"⚠️ *KONFIRMASI HAPUS SEMUA AKUN*\n\n"
                f"Anda akan menghapus SEMUA {len(accounts)} akun Anda!\n"
                f"Tindakan ini tidak dapat dibatalkan.\n\n"
                f"Apakah Anda yakin?",
                reply_markup=reply_markup,
                parse_mode=ParseMode.MARKDOWN)
            self.waiting_for_remove[user_id] = False
            return
        else:
            await update.message.reply_text("❌ Input tidak valid!")
            return

        if not aliases_to_remove:
            await update.message.reply_text("❌ Tidak ada akun yang valid untuk dihapus!")
            return

        # Simpan list alias yang akan dihapus
        self.pending_removals[user_id] = aliases_to_remove

        # Tampilkan konfirmasi dengan HANYA 2 tombol
        message = "⚠️ *KONFIRMASI HAPUS AKUN*\n\n"
        message += "Akun yang akan dihapus:\n"

        for alias in aliases_to_remove:
            if alias in accounts:
                nickname = accounts[alias].get('nickname', 'Unknown')
                message += f"• {escape_markdown(alias)} - {escape_markdown(nickname)}\n"

        message += f"\nTotal: {len(aliases_to_remove)} akun"

        keyboard = [[
            InlineKeyboardButton("✅ Ya, Hapus Semua yang Dipilih", callback_data="remove_selected_confirm"),
            InlineKeyboardButton("❌ Batal", callback_data="remove_cancel")
        ]]
        reply_markup = InlineKeyboardMarkup(keyboard)

        await update.message.reply_text(message, reply_markup=reply_markup, parse_mode=ParseMode.MARKDOWN)
        self.waiting_for_remove[user_id] = False

    async def set_vote_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /setvote - atur vote_id dan nominee_id"""
        user_id = str(update.effective_user.id)
        
        message = """⚙️ *ATUR VOTE ID & NOMINEE ID (HANYA UNTUK ANDA)*

📝 *Format:* `vote_id|nominee_id`

📋 *Contoh:* `712|784`

🎯 *Daftar Kandidat:*
• `711|764` = Jin
• `711|759` = Enhypen
• `711|755` = BOYNEXTDOOR
• `711|776` = TXT
• `711|757` = Cortis

🔧 *Alternatif:*
Kirim salah satu saja:
• `vote_id` (contoh: `711`)
• `nominee_id` (contoh: `764`)

❌ Kirim `cancel` untuk membatalkan."""
        
        await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)
        self.waiting_for_config[user_id] = True

    async def handle_config_input(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle input untuk konfigurasi"""
        user_id = str(update.effective_user.id)

        if user_id not in self.waiting_for_config or not self.waiting_for_config[user_id]:
            return

        text = update.message.text.strip()

        if text.lower() == 'cancel':
            await update.message.reply_text("❌ Pengaturan dibatalkan.")
            self.waiting_for_config[user_id] = False
            return

        try:
            if '|' in text:
                # Format: vote_id|nominee_id
                parts = text.split('|')
                if len(parts) != 2:
                    await update.message.reply_text("❌ Format salah! Gunakan: `vote_id|nominee_id`")
                    return
                
                vote_id = parts[0].strip()
                nominee_id = parts[1].strip()
                
                # Validasi numeric
                if not vote_id.isdigit() or not nominee_id.isdigit():
                    await update.message.reply_text("❌ Vote ID dan Nominee ID harus angka!")
                    return
                
                # Update config user
                self.storage.update_user_config_value(user_id, 'vote_id', vote_id)
                self.storage.update_user_config_value(user_id, 'nominee_id', nominee_id)
                
                await update.message.reply_text(
                    f"✅ *Konfigurasi Anda berhasil diupdate!*\n\n"
                    f"• Vote ID: `{vote_id}`\n"
                    f"• Nominee ID: `{nominee_id}`\n\n"
                    f"Gunakan `/config` untuk melihat konfigurasi lengkap Anda.",
                    parse_mode=ParseMode.MARKDOWN)
                
            elif text.isdigit():
                # Hanya satu angka, tanyakan apa yang mau diubah
                keyboard = [
                    [InlineKeyboardButton("Vote ID", callback_data=f"set_vote_{text}")],
                    [InlineKeyboardButton("Nominee ID", callback_data=f"set_nominee_{text}")]
                ]
                reply_markup = InlineKeyboardMarkup(keyboard)
                
                await update.message.reply_text(
                    f"❓ *Apa yang ingin diubah?*\n\n"
                    f"Angka: `{text}`\n\n"
                    f"Pilih salah satu:",
                    reply_markup=reply_markup,
                    parse_mode=ParseMode.MARKDOWN)
                
            else:
                await update.message.reply_text(
                    "❌ Input tidak valid! Harus angka.\n"
                    "Contoh: `712` atau `712|784`")
                return
                
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)[:100]}")
        
        self.waiting_for_config[user_id] = False

    async def global_config_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /globalconfig - hanya untuk admin"""
        user_id = str(update.effective_user.id)
        global_config = self.storage.load_global_config()
        
        # Cek apakah user admin
        admin_ids = global_config.get('admin_user_ids', [])
        if user_id not in admin_ids:
            await update.message.reply_text(
                "❌ *Akses Ditolak!*\n\n"
                "Perintah ini hanya untuk admin.",
                parse_mode=ParseMode.MARKDOWN)
            return
            
        await update.message.reply_text(
            f"⚙️ *KONFIGURASI GLOBAL*\n\n"
            f"• Max Vote per Akun: `{global_config.get('max_votes_per_account', 6)}`\n"
            f"• Delay antar Vote: `{global_config.get('delay_between_votes', 2)}s`\n"
            f"• Delay antar Akun: `{global_config.get('delay_between_accounts', 5)}s`\n"
            f"• Mode Iklan: `{'AKTIF' if global_config.get('ad_watching', True) else 'NONAKTIF'}`\n"
            f"• Retry on Failure: `{global_config.get('retry_on_failure', True)}`\n"
            f"• Max Retries: `{global_config.get('max_retries', 3)}`\n"
            f"• Use Proxies: `{global_config.get('use_proxies', True)}`\n"
            f"• Timeout: `{global_config.get('timeout_seconds', 30)}s`\n"
            f"• Auto Restart: `{global_config.get('auto_restart', False)}`\n\n"
            f"*Admin IDs:* {', '.join(admin_ids) if admin_ids else 'None'}\n\n"
            f"Untuk mengubah, kontak developer.",
            parse_mode=ParseMode.MARKDOWN)

    async def handle_document(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle document upload untuk import"""
        user_id = str(update.effective_user.id)
        document = update.message.document

        if document.file_name != 'accounts.txt':
            await update.message.reply_text("❌ Hanya menerima file `accounts.txt`")
            return

        # Download file
        await update.message.reply_text("📥 Mengunduh file...")

        try:
            file = await document.get_file()
            file_path = f"temp_{user_id}_{document.file_name}"
            await file.download_to_drive(file_path)

            # Baca token dari file
            with open(file_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()

            raw_tokens = [line.strip() for line in lines if line.strip() and not line.startswith('#')]

            if not raw_tokens:
                await update.message.reply_text("❌ Tidak ada token yang ditemukan di file!")
                os.remove(file_path)
                return

            await update.message.reply_text(f"🔍 Memverifikasi {len(raw_tokens)} token dari file...")

            # Verifikasi dulu semua token
            verified_tokens = []  # Token yang valid
            failed_tokens = []    # Token yang gagal dengan alasan
            
            for i, token in enumerate(raw_tokens, 1):
                try:
                    # Verifikasi token
                    prizm_account = PrizmAccount(token, "", f"temp_{i}")
                    success, nickname = prizm_account.verify()
                    
                    if success:
                        verified_tokens.append({
                            "token": token,
                            "nickname": nickname
                        })
                        # Progress update setiap 10 token
                        if len(verified_tokens) % 10 == 0:
                            await update.message.reply_text(
                                f"✅ {len(verified_tokens)}/{len(raw_tokens)} token valid...")
                    else:
                        failed_tokens.append(f"Token {i}: {nickname}")
                        
                except Exception as e:
                    failed_tokens.append(f"Token {i}: Error - {str(e)[:50]}")
                
                # Delay kecil antara verifikasi
                time.sleep(0.5)

            # Hapus file temp
            os.remove(file_path)

            # Jika tidak ada token yang valid
            if not verified_tokens:
                await update.message.reply_text(
                    f"❌ *TIDAK ADA TOKEN YANG VALID!*\n\n"
                    f"Semua {len(raw_tokens)} token gagal diverifikasi.\n"
                    f"Periksa token Anda dan coba lagi.",
                    parse_mode=ParseMode.MARKDOWN)
                return

            # Import hanya token yang valid
            tokens_to_import = [item["token"] for item in verified_tokens]
            result = self.storage.bulk_import_accounts(user_id, tokens_to_import)

            # Update nickname untuk akun yang diimport
            accounts = self.storage.get_user_accounts(user_id)
            for alias, account_data in accounts.items():
                if alias in result['imported']:
                    # Cari nickname dari verified_tokens
                    for verified in verified_tokens:
                        if verified["token"] == account_data["token"]:
                            self.storage.update_account_nickname(user_id, alias, verified["nickname"])
                            break

            # Kirim hasil
            message = f"✅ *IMPORT DARI FILE SELESAI!*\n\n"
            message += f"📊 *Hasil Verifikasi:*\n"
            message += f"• Total token: {len(raw_tokens)}\n"
            message += f"• Token valid: {len(verified_tokens)}\n"
            message += f"• Token invalid: {len(failed_tokens)}\n\n"
            message += f"📥 *Hasil Import:*\n"
            message += f"• Berhasil diimport: {len(result['imported'])} akun\n"
            message += f"• Gagal diimport: {len(result['failed'])} akun\n"

            if failed_tokens and len(failed_tokens) <= 10:
                message += f"\n❌ *Token Invalid:*\n"
                for error in failed_tokens:
                    message += f"• {escape_markdown(error)}\n"
            elif failed_tokens:
                message += f"\n❌ *{len(failed_tokens)} token invalid (tampilkan 5 pertama):*\n"
                for error in failed_tokens[:5]:
                    message += f"• {escape_markdown(error)}\n"
                message += f"• ... dan {len(failed_tokens) - 5} lainnya\n"

            if result['failed']:
                message += f"\n⚠️ *Import Gagal:*\n"
                for error in result['failed'][:3]:
                    message += f"• {escape_markdown(error)}\n"

            message += f"\n📁 Gunakan `/list` untuk melihat semua akun."

            await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)

        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)[:100]}")

    async def handle_bulk_input(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle input bulk tokens - DIPERBAIKI: Verifikasi dulu sebelum simpan"""
        user_id = str(update.effective_user.id)

        if user_id not in self.waiting_for_bulk or not self.waiting_for_bulk[user_id]:
            return

        text = update.message.text
        user_id = str(update.effective_user.id)

        # Parse tokens dari text
        raw_tokens = [line.strip() for line in text.split('\n') if line.strip()]

        if not raw_tokens:
            await update.message.reply_text("❌ Tidak ada token yang ditemukan!")
            self.waiting_for_bulk[user_id] = False
            return

        await update.message.reply_text(f"🔍 Memverifikasi {len(raw_tokens)} token...")

        # Verifikasi dulu semua token
        verified_tokens = []  # Token yang valid
        failed_tokens = []    # Token yang gagal dengan alasan
        
        for i, token in enumerate(raw_tokens, 1):
            try:
                # Verifikasi token
                prizm_account = PrizmAccount(token, "", f"temp_{i}")
                success, nickname = prizm_account.verify()
                
                if success:
                    verified_tokens.append({
                        "token": token,
                        "nickname": nickname
                    })
                    # Progress update setiap 10 token
                    if len(verified_tokens) % 10 == 0:
                        await update.message.reply_text(
                            f"✅ {len(verified_tokens)}/{len(raw_tokens)} token valid...")
                else:
                    failed_tokens.append(f"Token {i}: {nickname}")
                    
            except Exception as e:
                failed_tokens.append(f"Token {i}: Error - {str(e)[:50]}")
            
            # Delay kecil antara verifikasi
            time.sleep(0.5)

        # Jika tidak ada token yang valid
        if not verified_tokens:
            await update.message.reply_text(
                f"❌ *TIDAK ADA TOKEN YANG VALID!*\n\n"
                f"Semua {len(raw_tokens)} token gagal diverifikasi.\n"
                f"Periksa token Anda dan coba lagi.",
                parse_mode=ParseMode.MARKDOWN)
            self.waiting_for_bulk[user_id] = False
            return

        # Import hanya token yang valid
        tokens_to_import = [item["token"] for item in verified_tokens]
        result = self.storage.bulk_import_accounts(user_id, tokens_to_import)

        # Update nickname untuk akun yang diimport
        accounts = self.storage.get_user_accounts(user_id)
        for alias, account_data in accounts.items():
            if alias in result['imported']:
                # Cari nickname dari verified_tokens
                for verified in verified_tokens:
                    if verified["token"] == account_data["token"]:
                        self.storage.update_account_nickname(user_id, alias, verified["nickname"])
                        break

        # Kirim hasil
        message = f"🎉 *IMPORT BULK SELESAI!*\n\n"
        message += f"📊 *Hasil Verifikasi:*\n"
        message += f"• Total token: {len(raw_tokens)}\n"
        message += f"• Token valid: {len(verified_tokens)}\n"
        message += f"• Token invalid: {len(failed_tokens)}\n\n"
        message += f"📥 *Hasil Import:*\n"
        message += f"• Berhasil diimport: {len(result['imported'])} akun\n"
        message += f"• Gagal diimport: {len(result['failed'])} akun\n"

        if failed_tokens and len(failed_tokens) <= 10:
            message += f"\n❌ *Token Invalid:*\n"
            for error in failed_tokens:
                message += f"• {escape_markdown(error)}\n"
        elif failed_tokens:
            message += f"\n❌ *{len(failed_tokens)} token invalid (tampilkan 5 pertama):*\n"
            for error in failed_tokens[:5]:
                message += f"• {escape_markdown(error)}\n"
            message += f"• ... dan {len(failed_tokens) - 5} lainnya\n"

        if result['failed']:
            message += f"\n⚠️ *Import Gagal:*\n"
            for error in result['failed'][:3]:
                message += f"• {escape_markdown(error)}\n"

        message += f"\n📁 Gunakan `/list` para melihat semua akun."

        await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)
        self.waiting_for_bulk[user_id] = False

    async def handle_account_data(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle input data akun tunggal"""
        user_id = str(update.effective_user.id)

        # Cek jika sedang menunggu input bulk
        if user_id in self.waiting_for_bulk and self.waiting_for_bulk[user_id]:
            await self.handle_bulk_input(update, context)
            return

        # Cek jika sedang menunggu input remove
        if user_id in self.waiting_for_remove and self.waiting_for_remove[user_id]:
            await self.handle_remove_input(update, context)
            return
            
        # Cek jika sedang menunggu input config
        if user_id in self.waiting_for_config and self.waiting_for_config[user_id]:
            await self.handle_config_input(update, context)
            return

        text = update.message.text

        try:
            parts = text.split('|')
            if len(parts) < 2:
                await update.message.reply_text(
                    "❌ Format salah!\n"
                    "Gunakan: `alias|token|device_id`\n"
                    "device_id bisa dikosongkan",
                    parse_mode=ParseMode.MARKDOWN)
                return

            alias = parts[0].strip()
            token = parts[1].strip()
            device_id = parts[2].strip() if len(parts) > 2 and parts[2].strip() else ""

            await update.message.reply_text("🔍 Verifikasi token...")

            # Verifikasi token
            account = PrizmAccount(token, device_id, alias)
            success, nickname = account.verify()

            if success:
                # Simpan akun
                self.storage.add_account(user_id, alias, token, device_id, nickname)

                await update.message.reply_text(
                    f"✅ *Akun berhasil ditambahkan!*\n\n"
                    f"• Alias: {escape_markdown(alias)}\n"
                    f"• Nickname: {escape_markdown(nickname)}\n"
                    f"• Device ID: {escape_markdown(device_id) if device_id else 'Auto generate'}\n\n"
                    f"Gunakan `/list` untuk melihat semua akun.",
                    parse_mode=ParseMode.MARKDOWN)
            else:
                await update.message.reply_text(
                    f"❌ Token invalid!\n"
                    f"Error: {escape_markdown(str(nickname))}\n\n"
                    f"Coba periksa token dan coba lagi.")

        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)[:100]}")

    async def list_accounts(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /list"""
        user_id = str(update.effective_user.id)
        accounts = self.storage.get_user_accounts(user_id)

        if not accounts:
            await update.message.reply_text(
                "📭 Anda belum menambahkan akun.\nGunakan `/add` atau `/bulk` untuk menambah akun.")
            return

        # Pagination
        page = int(context.args[0]) if context.args and context.args[0].isdigit() else 1
        accounts_list = list(accounts.items())
        per_page = 10
        total_pages = (len(accounts_list) + per_page - 1) // per_page
        page = max(1, min(page, total_pages))

        start_idx = (page - 1) * per_page
        end_idx = min(start_idx + per_page, len(accounts_list))

        message = f"📋 *DAFTAR AKUN ANDA* (Halaman {page}/{total_pages})\n\n"

        for alias, data in accounts_list[start_idx:end_idx]:
            message += f"• *{escape_markdown(alias)}*\n"
            message += f"  👤 {escape_markdown(data.get('nickname', 'Unknown'))}\n"
            message += f"  🗳️ Total Vote: {data.get('total_votes', 0)}\n"
            message += f"  ⏰ Terakhir: {data.get('last_used', 'Belum pernah')}\n\n"

        message += f"Total: {len(accounts)} akun\n"

        # Pagination buttons
        keyboard = []
        if page > 1:
            keyboard.append(InlineKeyboardButton("⬅️ Sebelumnya", callback_data=f"list_{page-1}"))
        if page < total_pages:
            keyboard.append(InlineKeyboardButton("Selanjutnya ➡️", callback_data=f"list_{page+1}"))

        if keyboard:
            reply_markup = InlineKeyboardMarkup([keyboard])
            await update.message.reply_text(message, reply_markup=reply_markup, parse_mode=ParseMode.MARKDOWN)
        else:
            await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)

    async def verify_all_accounts(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /verify - verifikasi semua akun"""
        user_id = str(update.effective_user.id)
        accounts = self.storage.get_user_accounts(user_id)

        if not accounts:
            await update.message.reply_text("📭 Tidak ada akun untuk diverifikasi.")
            return

        await update.message.reply_text(f"🔍 Memverifikasi {len(accounts)} akun...")

        verified = 0
        failed = []

        for alias, account_data in accounts.items():
            token = account_data['token']
            device_id = account_data.get('device_id', '')

            prizm_account = PrizmAccount(token, device_id, alias)
            success, nickname = prizm_account.verify()

            if success:
                self.storage.update_account_nickname(user_id, alias, nickname)
                verified += 1
            else:
                failed.append(f"{alias}: {nickname}")

        message = f"✅ *VERIFIKASI SELESAI!*\n\n"
        message += f"• Total akun: {len(accounts)}\n"
        message += f"• Berhasil: {verified}\n"
        message += f"• Gagal: {len(failed)}\n"

        if failed:
            message += f"\n❌ *Gagal Verifikasi:*\n"
            for error in failed[:5]:
                message += f"• {escape_markdown(error)}\n"
            if len(failed) > 5:
                message += f"• ... dan {len(failed) - 5} lainnya\n"

        await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)

    async def vote_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /vote - DIPERBAIKI untuk multi-user"""
        user_id = str(update.effective_user.id)
        accounts = self.storage.get_user_accounts(user_id)

        if not accounts:
            await update.message.reply_text(
                "❌ Anda belum menambahkan akun.\n"
                "Gunakan `/add` atau `/bulk` untuk menambah akun terlebih dahulu.")
            return

        # PERBAIKAN: Cek per user, bukan global
        if self.user_voting_status.get(user_id, False):
            await update.message.reply_text(
                "⚠️ Anda sedang menjalankan voting!\n"
                "Gunakan `/stop` untuk menghentikan voting Anda.")
            return

        # Ambil config user dan global
        user_config = self.storage.load_user_config(user_id)
        global_config = self.storage.load_global_config()
        
        keyboard = [[
            InlineKeyboardButton("✅ Ya, Mulai Voting", callback_data="vote_confirm")
        ], [InlineKeyboardButton("❌ Batal", callback_data="vote_cancel")]]
        reply_markup = InlineKeyboardMarkup(keyboard)

        await update.message.reply_text(
            f"🎯 *KONFIRMASI VOTING*\n\n"
            f"• Jumlah Akun: {len(accounts)}\n"
            f"• Vote ID: {user_config.get('vote_id', '712')}\n"
            f"• Nominee ID: {user_config.get('nominee_id', '784')}\n"
            f"• Maks Vote Per Akun: {global_config.get('max_votes_per_account', 6)}\n\n"
            f"Mulai voting?",
            reply_markup=reply_markup,
            parse_mode=ParseMode.MARKDOWN)

    async def run_voting_bg(self, query, user_id: str):
        """Jalankan voting di background - DIPERBAIKI untuk multi-user"""
        # PERBAIKAN: Set status voting untuk user ini
        self.user_voting_status[user_id] = True

        accounts = self.storage.get_user_accounts(user_id)
        user_config = self.storage.load_user_config(user_id)  # Config user
        global_config = self.storage.load_global_config()     # Config global
        proxies = self.storage.load_proxies()

        vote_id = user_config.get('vote_id', '712')
        nominee_id = user_config.get('nominee_id', '784')
        max_per_account = global_config.get('max_votes_per_account', 6)
        watch_ad = global_config.get('ad_watching', True)

        total_votes = 0
        proxy_index = 0
        successful_accounts = 0
        failed_accounts = 0

        await self.send_voting_update(
            query, f"🚀 *VOTING DIMULAI!*\n\n"
            f"• Akun: {len(accounts)}\n"
            f"• Vote ID: {vote_id}\n"
            f"• Nominee ID: {nominee_id}\n"
            f"• Target: {max_per_account} per akun\n"
            f"• Mode Iklan: {'AKTIF' if watch_ad else 'NONAKTIF'}\n\n"
            f"⏳ Memproses...")

        for alias, account_data in accounts.items():
            # PERBAIKAN: Cek status per user
            if not self.user_voting_status.get(user_id, False):
                break

            try:
                token = account_data['token']
                device_id = account_data.get('device_id', '')
                nickname = account_data.get('nickname', alias)  # Ambil nickname, fallback ke alias

                account = PrizmAccount(token, device_id, alias)
                worker = PrizmVoteWorker(account)

                await self.send_voting_update(query, f"🔍 *{nickname}*: Memulai...")

                # Cek status dulu
                status = worker.check_vote_status(vote_id)
                if not status:
                    await self.send_voting_update(query, f"❌ *{nickname}*: Gagal cek status")
                    failed_accounts += 1
                    time.sleep(2)
                    continue

                # Cek kuota
                used = status.get('usedVoteCount', 0)
                allowed = status.get('allowedVoteCount', 0)
                if used >= allowed:
                    await self.send_voting_update(
                        query, f"⚠️ *{nickname}*: Kuota habis ({used}/{allowed})")
                    time.sleep(1)
                    continue

                # Coba klaim benefit share jika belum
                if not status.get('isShared', True):
                    await self.send_voting_update(query, f"🎁 *{nickname}*: Klaim benefit share...")
                    if worker.claim_share_benefit(vote_id):
                        time.sleep(2)
                        # Cek ulang status setelah benefit
                        status = worker.check_vote_status(vote_id)
                        if status:
                            used = status.get('usedVoteCount', 0)
                            allowed = status.get('allowedVoteCount', 0)

                # Hitung sisa kuota
                remaining = max(0, allowed - used)
                max_votes_for_account = min(remaining, max_per_account)

                if max_votes_for_account <= 0:
                    await self.send_voting_update(query, f"⚠️ *{nickname}*: Tidak ada kuota tersedia")
                    continue

                await self.send_voting_update(
                    query, f"📊 *{nickname}*: {max_votes_for_account} vote tersedia")

                # Voting loop untuk akun ini
                votes_this_account = 0
                for vote_num in range(max_votes_for_account):
                    # PERBAIKAN: Cek status per user
                    if not self.user_voting_status.get(user_id, False):
                        break

                    await self.send_voting_update(
                        query, f"🗳️ *{nickname}*: Vote {vote_num + 1}/{max_votes_for_account}...")

                    success, result = worker.vote_once(vote_id, nominee_id, watch_ad)

                    if success:
                        total_votes += 1
                        votes_this_account += 1
                        self.storage.update_account_stats(user_id, alias)
                        await self.send_voting_update(
                            query, f"✅ *{nickname}*: Berhasil! (Total: {total_votes})")

                        # Delay antara vote
                        if vote_num < max_votes_for_account - 1:
                            delay = random.uniform(
                                global_config.get('delay_between_votes', 2),
                                global_config.get('delay_between_votes', 2) + 1)
                            time.sleep(delay)
                    else:
                        error_msg = result.get('error', 'Unknown') if isinstance(result, dict) else str(result)
                        if 'kuota_habis' in str(result):
                            await self.send_voting_update(query, f"⚠️ *{nickname}*: Kuota habis")
                            break
                        else:
                            await self.send_voting_update(query, f"❌ *{nickname}*: Gagal - {error_msg}")
                            break

                if votes_this_account > 0:
                    successful_accounts += 1
                    await self.send_voting_update(
                        query, f"✓ *{nickname}*: {votes_this_account} vote berhasil")
                else:
                    failed_accounts += 1

            except Exception as e:
                await self.send_voting_update(query, f"⚠️ *{nickname}*: Error - {str(e)[:50]}")
                failed_accounts += 1

            # Delay sebelum ganti akun
            if self.user_voting_status.get(user_id, False):
                delay = random.uniform(
                    global_config.get('delay_between_accounts', 5),
                    global_config.get('delay_between_accounts', 5) + 3)
                time.sleep(delay)

        # PERBAIKAN: Set status voting untuk user ini = False
        self.user_voting_status[user_id] = False

        await self.send_voting_update(
            query, f"🏁 *VOTING SELESAI!*\n\n"
            f"• Vote ID: {vote_id}\n"
            f"• Nominee ID: {nominee_id}\n"
            f"• Total Vote: {total_votes}\n"
            f"• Akun Berhasil: {successful_accounts}\n"
            f"• Akun Gagal: {failed_accounts}\n\n"
            f"🎉 Terima kasih!")

    async def send_voting_update(self, query, message: str):
        """Update pesan voting"""
        try:
            await query.edit_message_text(message, parse_mode=ParseMode.MARKDOWN)
        except:
            pass

    async def stop_voting(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /stop - DIPERBAIKI untuk multi-user"""
        user_id = str(update.effective_user.id)

        # PERBAIKAN: Cek per user
        if self.user_voting_status.get(user_id, False):
            self.user_voting_status[user_id] = False
            await update.message.reply_text("🛑 Voting ANDA dihentikan!")
        else:
            await update.message.reply_text("ℹ️ Tidak ada voting yang berjalan untuk akun Anda.")

    async def stats_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /stats"""
        user_id = str(update.effective_user.id)
        accounts = self.storage.get_user_accounts(user_id)

        total_votes = sum(acc.get('total_votes', 0) for acc in accounts.values())
        active_accounts = sum(1 for acc in accounts.values() if acc.get('is_active', True))

        message = (f"📊 *STATISTIK AKUN ANDA*\n\n"
                   f"• Total Akun: {len(accounts)}\n"
                   f"• Akun Aktif: {active_accounts}\n"
                   f"• Total Vote: {total_votes}\n"
                   f"• Vote Hari Ini: {self.vote_counts.get(user_id, 0)}\n\n")

        if self.current_results:
            message += (f"📈 *HASIL TERAKHIR*\n"
                       f"• Berhasil: {self.current_results.get('success', 0)}\n"
                       f"• Gagal: {self.current_results.get('failed', 0)}\n")

        await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)

    async def config_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handler untuk command /config - config user"""
        user_id = str(update.effective_user.id)
        user_config = self.storage.load_user_config(user_id)
        global_config = self.storage.load_global_config()

        message = (f"⚙️ *KONFIGURASI ANDA*\n\n"
                   f"• Vote ID: `{user_config.get('vote_id', '712')}`\n"
                   f"• Nominee ID: `{user_config.get('nominee_id', '784')}`\n\n"
                   f"⚙️ *KONFIGURASI GLOBAL*\n"
                   f"• Max Vote per Akun: `{global_config.get('max_votes_per_account', 6)}`\n"
                   f"• Delay antar Vote: `{global_config.get('delay_between_votes', 2)}s`\n"
                   f"• Delay antar Akun: `{global_config.get('delay_between_accounts', 5)}s`\n"
                   f"• Mode Iklan: `{'AKTIF' if global_config.get('ad_watching', True) else 'NONAKTIF'}`\n\n"
                   f"Gunakan `/setvote` untuk mengubah Vote ID & Nominee ID Anda.\n"
                   f"Gunakan `/globalconfig` untuk melihat detail global (admin only).")

        await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)

    def setup_handlers(self):
        """Setup semua handlers"""
        self.application.add_handler(CommandHandler("start", self.start))
        self.application.add_handler(CommandHandler("help", self.help_command))
        self.application.add_handler(CommandHandler("add", self.add_account))
        self.application.add_handler(CommandHandler("bulk", self.bulk_import))
        self.application.add_handler(CommandHandler("import", self.import_from_file))
        self.application.add_handler(CommandHandler("list", self.list_accounts))
        self.application.add_handler(CommandHandler("remove", self.remove_account))
        self.application.add_handler(CommandHandler("verify", self.verify_all_accounts))
        self.application.add_handler(CommandHandler("vote", self.vote_command))
        self.application.add_handler(CommandHandler("stop", self.stop_voting))
        self.application.add_handler(CommandHandler("stats", self.stats_command))
        self.application.add_handler(CommandHandler("config", self.config_command))
        self.application.add_handler(CommandHandler("setvote", self.set_vote_command))
        self.application.add_handler(CommandHandler("globalconfig", self.global_config_command))

        # Document handler untuk import file
        self.application.add_handler(MessageHandler(filters.Document.ALL, self.handle_document))

        # Message handlers
        self.application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_account_data))

        # Callback handlers
        self.application.add_handler(CallbackQueryHandler(self.vote_callback, pattern="^vote_"))
        self.application.add_handler(CallbackQueryHandler(self.list_callback, pattern="^list_"))
        self.application.add_handler(CallbackQueryHandler(self.remove_callback, pattern="^remove_"))
        self.application.add_handler(CallbackQueryHandler(self.config_callback, pattern="^set_"))

    async def vote_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Callback untuk voting - DIPERBAIKI untuk event loop"""
        query = update.callback_query
        await query.answer()

        if query.data == "vote_confirm":
            user_id = str(query.from_user.id)
            await query.edit_message_text("🚀 *Memulai voting...*", parse_mode=ParseMode.MARKDOWN)
            context.application.create_task(self.run_voting_bg(query, user_id))
        else:
            await query.edit_message_text("❌ Voting dibatalkan.")

    async def config_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Callback untuk konfigurasi"""
        query = update.callback_query
        await query.answer()

        data = query.data
        user_id = str(query.from_user.id)

        if data.startswith("set_vote_"):
            vote_id = data.replace("set_vote_", "")
            self.storage.update_user_config_value(user_id, 'vote_id', vote_id)
            await query.edit_message_text(
                f"✅ *Vote ID Anda berhasil diupdate!*\n\n"
                f"Vote ID: `{vote_id}`\n\n"
                f"Gunakan `/config` untuk melihat konfigurasi lengkap Anda.",
                parse_mode=ParseMode.MARKDOWN)

        elif data.startswith("set_nominee_"):
            nominee_id = data.replace("set_nominee_", "")
            self.storage.update_user_config_value(user_id, 'nominee_id', nominee_id)
            await query.edit_message_text(
                f"✅ *Nominee ID Anda berhasil diupdate!*\n\n"
                f"Nominee ID: `{nominee_id}`\n\n"
                f"Gunakan `/config` untuk melihat konfigurasi lengkap Anda.",
                parse_mode=ParseMode.MARKDOWN)

    async def remove_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Callback untuk menghapus akun - DIPERBAIKI dengan tombol sederhana"""
        query = update.callback_query
        await query.answer()

        data = query.data
        user_id = str(query.from_user.id)

        if data == "remove_cancel":
            await query.edit_message_text("❌ Penghapusan dibatalkan.")
            if user_id in self.pending_removals:
                del self.pending_removals[user_id]
            return

        if data == "remove_all_user_confirm":
            accounts = self.storage.get_user_accounts(user_id)
            account_count = len(accounts)

            # Hapus semua akun user
            self.storage.remove_multiple_accounts(user_id, list(accounts.keys()))

            await query.edit_message_text(
                f"✅ *SEMUA AKUN ANDA TELAH DIHAPUS!*\n\n"
                f"• Total akun yang dihapus: {account_count}\n"
                f"• Gunakan `/add` atau `/bulk` untuk menambah akun baru.",
                parse_mode=ParseMode.MARKDOWN)
            return

        if data == "remove_selected_confirm":
            if user_id not in self.pending_removals or not self.pending_removals[user_id]:
                await query.edit_message_text("❌ Data penghapusan tidak ditemukan. Coba lagi.")
                return

            aliases_to_remove = self.pending_removals[user_id]
            
            # Hapus akun yang dipilih
            removed_count = self.storage.remove_multiple_accounts(user_id, aliases_to_remove)

            # Hapus dari pending removals
            del self.pending_removals[user_id]

            if removed_count > 0:
                await query.edit_message_text(
                    f"✅ *AKUN BERHASIL DIHAPUS!*\n\n"
                    f"• Total akun yang dihapus: {removed_count}\n"
                    f"• Gunakan `/list` untuk melihat daftar akun yang tersisa.",
                    parse_mode=ParseMode.MARKDOWN)
            else:
                await query.edit_message_text(
                    "❌ Tidak ada akun yang berhasil dihapus.\n"
                    "Mungkin akun sudah tidak ada.",
                    parse_mode=ParseMode.MARKDOWN)
            return

    async def list_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Callback untuk pagination list"""
        query = update.callback_query
        await query.answer()

        page = int(query.data.replace("list_", ""))
        user_id = str(query.from_user.id)

        accounts = self.storage.get_user_accounts(user_id)
        accounts_list = list(accounts.items())
        per_page = 10
        total_pages = (len(accounts_list) + per_page - 1) // per_page

        start_idx = (page - 1) * per_page
        end_idx = min(start_idx + per_page, len(accounts_list))

        message = f"📋 *DAFTAR AKUN ANDA* (Halaman {page}/{total_pages})\n\n"

        for alias, data in accounts_list[start_idx:end_idx]:
            message += f"• *{escape_markdown(alias)}*\n"
            message += f"  👤 {escape_markdown(data.get('nickname', 'Unknown'))}\n"
            message += f"  🗳️ Total Vote: {data.get('total_votes', 0)}\n"
            message += f"  ⏰ Terakhir: {data.get('last_used', 'Belum pernah')}\n\n"

        message += f"Total: {len(accounts)} akun\n"

        # Pagination buttons
        keyboard = []
        if page > 1:
            keyboard.append(InlineKeyboardButton("⬅️ Sebelumnya", callback_data=f"list_{page-1}"))
        if page < total_pages:
            keyboard.append(InlineKeyboardButton("Selanjutnya ➡️", callback_data=f"list_{page+1}"))

        reply_markup = InlineKeyboardMarkup([keyboard]) if keyboard else None

        await query.edit_message_text(message, reply_markup=reply_markup, parse_mode=ParseMode.MARKDOWN)

    def run(self):
        """Jalankan bot"""
        self.application = Application.builder().token(self.token).build()
        self.setup_handlers()

        print("🤖 Bot Telegram sedang berjalan...")
        print("📊 Statistik:")
        print(f"   • File accounts.json: {os.path.exists('accounts.json')}")
        print(f"   • File user_configs.json: {os.path.exists('user_configs.json')}")
        print(f"   • File global_config.json: {os.path.exists('global_config.json')}")
        print(f"   • File proxies.txt: {os.path.exists('proxies.txt')}")
        print("\n✅ FITUR BARU: Token diverifikasi dulu sebelum disimpan!")
        print("✅ Hanya token valid yang akan masuk ke database")
        print("✅ Sistem penghapusan dengan tombol sederhana")
        print("Tekan Ctrl+C untuk berhenti")

        self.application.run_polling(allowed_updates=Update.ALL_TYPES)

# ====================== MAIN ======================
def main():
    """Program utama"""
    print("\n" + "=" * 60)
    print("🤖 PRIZM VOTE TELEGRAM BOT - VERIFIKASI SEBELUM SIMPAN")
    print("=" * 60)

    TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")

    if not TELEGRAM_TOKEN:
        print("\n❌ ERROR: Telegram Token tidak ditemukan!")
        print("Cara setup:")
        print("1. Buat bot di @BotFather")
        print("2. Dapatkan token")
        print("3. Set environment variable:")
        print("   Koyeb: `koyeb secret create TELEGRAM_TOKEN=your_token`")
        print("   Local: `export TELEGRAM_TOKEN=your_token`")
        return

    bot_manager = TelegramBotManager(TELEGRAM_TOKEN)
    bot_manager.run()

if __name__ == "__main__":
    try:
        setup_signal_handlers()
        main()
    except KeyboardInterrupt:
        print("\n\n👋 Bot dihentikan")
    except Exception as e:
        print(f"\n❌ ERROR: {str(e)}")