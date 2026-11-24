from functools import wraps
import base64
import concurrent.futures
import datetime as dt
from decimal import Decimal
import hashlib
import html as html_lib
import json
import math
import os
from pathlib import Path
import re
import mimetypes
import hmac
import secrets
import smtplib
import ssl
import socket
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import tempfile
from io import BytesIO
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from flask import Flask, Response, g, has_request_context, jsonify, redirect, render_template, request, send_file, send_from_directory, session, url_for
import mysql.connector
from mysql.connector import errorcode
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from PIL import Image, UnidentifiedImageError
import menu_access
from apps.automacao.source.arduino_monitor import read_device as read_arduino, unavailable as arduino_unavailable

from apps.financeiro.pdf_import import (
    FinancePdfImportError,
    extract_bank_statement_pdf,
    extract_installment_pdf,
    extract_installment_pdf_page,
)
from apps.financeiro.pdf_report import FinancePdfReportError, build_finance_titles_pdf
from apps.financeiro.pix import PixPayloadError, build_static_pix_payload
from apps.tecnologia.monitor import (
    build_network_diagnosis,
    device_network_addresses,
    discover_computers,
    discover_printers,
    huawei_credential_env_prefix,
    huawei_credentials_configured,
    measure_internet_speed,
    network_mac_addresses,
    network_scan_subnets,
    scan_unregistered_network,
    normalize_device_payload,
    probe_device,
)
from apps.chamados.conky_sync import (
    CHAMADO_TO_CONKY,
    CONKY_TO_CHAMADO,
    load_task_file_unlocked,
    new_sync_key,
    next_task_id,
    save_task_file_unlocked,
    task_file_lock,
    timestamp_epoch,
    timestamp_text,
)


BASE_DIR = Path(__file__).resolve().parent
BACKUP_FORMAT = "nanotechsoft.portal.backup"
BACKUP_VERSION = 1
MAX_BACKUP_BYTES = int(os.environ.get("NS_BACKUP_MAX_BYTES", str(25 * 1024 * 1024)))
MAX_FINANCE_PDF_BYTES = 15 * 1024 * 1024
MAX_FINANCE_ATTACHMENT_BYTES = 15 * 1024 * 1024


def load_env_file(path):
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and os.environ.get(key) in (None, ""):
            os.environ[key] = value


def resolve_env_file(value):
    path = Path(value)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def load_runtime_env():
    configured = os.environ.get("NANOTECH_ENV_FILE")
    if configured:
        load_env_file(resolve_env_file(configured))
        return

    for filename in (".env", ".env_local"):
        path = BASE_DIR / filename
        if path.exists():
            load_env_file(path)
            return


load_runtime_env()


def env_flag(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "sim", "on"}


def deployment_runtime_settings(environ=None):
    environ = os.environ if environ is None else environ
    render_runtime = str(environ.get("RENDER") or "").strip().lower() == "true"
    if render_runtime:
        # O Render deste ecossistema nunca e um servidor operacional local. A
        # plataforma define RENDER=true automaticamente; usa-lo como trava
        # evita que um servico antigo perca as variaveis do Blueprint e volte
        # a aceitar escrita ou a expor o contrato errado.
        return {
            "render": True,
            "mode": "cloud-readonly",
            "readOnly": True,
            "cacheProvider": str(environ.get("NS_CACHE_PROVIDER") or "alwaysdata").strip().lower(),
        }
    mode = str(environ.get("NS_DEPLOY_MODE") or "local").strip().lower()
    read_only_value = str(environ.get("NS_READ_ONLY") or "").strip().lower()
    return {
        "render": False,
        "mode": mode,
        "readOnly": mode == "cloud-readonly" or read_only_value in {"1", "true", "yes", "sim", "on"},
        "cacheProvider": str(environ.get("NS_CACHE_PROVIDER") or "").strip().lower(),
    }


DEPLOYMENT_RUNTIME = deployment_runtime_settings()
RENDER_RUNTIME = DEPLOYMENT_RUNTIME["render"]
DEPLOY_MODE = DEPLOYMENT_RUNTIME["mode"]
CLOUD_READ_ONLY = DEPLOYMENT_RUNTIME["readOnly"]
CACHE_PROVIDER = DEPLOYMENT_RUNTIME["cacheProvider"]
CACHE_MAX_AGE_SECONDS = max(60, int(os.environ.get("NS_CACHE_MAX_AGE_SECONDS", "900")))

APPS_DIR = BASE_DIR / "apps"
ALLOWED_APPS_FILE = BASE_DIR / "apps_liberados.txt"
CLIENT_CONTRACTS_FILE = Path(
    os.environ.get("CLIENTES_MODULOS_FILE")
    or os.environ.get("CLIENT_CONFIG_FILE")
    or str(BASE_DIR / "clientes-modulos.json")
)
if not CLIENT_CONTRACTS_FILE.is_absolute():
    CLIENT_CONTRACTS_FILE = BASE_DIR / CLIENT_CONTRACTS_FILE


def app_source_dir(app_key):
    return APPS_DIR / app_key / "source"


AUTOMACAO_DIR = Path(os.environ.get(
    "AUTOMACAO_APP_DIR",
    str(app_source_dir("automacao")),
))
FINANCEIRO_DIR = BASE_DIR / "apps" / "financeiro"
FINANCEIRO_STATIC_DIR = FINANCEIRO_DIR / "static"
FINANCEIRO_ATTACHMENTS_DIR = Path(os.environ.get(
    "FINANCEIRO_ATTACHMENTS_DIR",
    str(FINANCEIRO_DIR / "dados" / "anexos"),
))
NANOPONTO_DIR = Path(os.environ.get("NANOPONTO_APP_DIR", str(app_source_dir("nanoponto"))))
ZAP_DIR = Path(os.environ.get("ZAP_APP_DIR", str(app_source_dir("zap"))))
NANOSTORE_DIR = Path(os.environ.get("NANOSTORE_APP_DIR", str(app_source_dir("nanostore"))))
GPSMUSICAL_DIR = Path(os.environ.get("GPSMUSICAL_APP_DIR", str(app_source_dir("gpsmusical"))))
BPA_DIR = Path(os.environ.get("BPA_APP_DIR", str(app_source_dir("bpa"))))
TATOO_DIR = Path(os.environ.get("TATOO_APP_DIR", str(app_source_dir("tatoo"))))
SPED_DIR = Path(os.environ.get("SPED_APP_DIR", str(app_source_dir("sped"))))
TECNOLOGIA_DIR = Path(os.environ.get("TECNOLOGIA_APP_DIR", str(app_source_dir("tecnologia"))))
IMPRESSORAS_DIR = Path(os.environ.get("IMPRESSORAS_APP_DIR", str(app_source_dir("impressoras"))))
CHAMADOS_DIR = Path(os.environ.get("CHAMADOS_APP_DIR", str(app_source_dir("chamados"))))
CHAMADOS_UPLOAD_DIR = Path(os.environ.get(
    "CHAMADOS_UPLOAD_DIR",
    str(APPS_DIR / "chamados" / "uploads"),
))
NANOTECH_SHARED_DIR = Path(os.environ.get("NANOTECH_SHARED_DIR", str(APPS_DIR / "shared")))
FINANCEIRO_COLLECTIONS = (
    "contas",
    "categorias",
    "lancamentos",
    "imports",
    "reconciliations",
    "ignoredBankTransactions",
    "favorecidos",
    "titulos",
    "compras",
)
FINANCEIRO_VIEWS = {
    "dashboard",
    "lancamentos",
    "contas",
    "categorias",
    "cadastros",
    "importar",
    "conciliacao",
    "compras",
    "pagar",
    "receber",
    "config",
    "contabilidade",
}
FINANCEIRO_ACTIVE_PAGES = {
    "dashboard": "dashboards",
    "categorias": "cadastros",
    "cadastros": "cadastros",
    "conciliacao": "workflow",
    "compras": "compras",
    "contas": "financeiro",
    "pagar": "financeiro",
    "receber": "financeiro",
    "lancamentos": "relatorios",
    "importar": "import_export",
    "config": "config",
    "contabilidade": "config",
}
AUTOMACAO_PORT = int(os.environ.get("AUTOMACAO_PORT", "8890"))
AUTOMACAO_BASE_URL = f"http://127.0.0.1:{AUTOMACAO_PORT}"
AUTOMACAO_STARTUP_WAIT = float(os.environ.get("AUTOMACAO_STARTUP_WAIT", "60"))
NANOPONTO_PORT = int(os.environ.get("NANOPONTO_PORT", "8891"))
NANOPONTO_BASE_URL = f"http://127.0.0.1:{NANOPONTO_PORT}"
ZAP_PORT = int(os.environ.get("ZAP_PORT", "8892"))
ZAP_BASE_URL = f"http://127.0.0.1:{ZAP_PORT}"
NANOSTORE_PORT = int(os.environ.get("NANOSTORE_PORT", "8893"))
NANOSTORE_BASE_URL = f"http://127.0.0.1:{NANOSTORE_PORT}"


RIOB_PROXY_ONLY = str(os.environ.get("RIOB_PROXY_ONLY") or "").strip().lower() in {"1", "true", "yes", "sim", "on"}


def resolve_riob_base_url():
    configured = str(os.environ.get("RIOB_BASE_URL") or "").strip()
    render_runtime = str(os.environ.get("RENDER") or "").strip().lower() == "true"
    configured_host = urllib.parse.urlparse(configured).hostname if configured else ""
    if RIOB_PROXY_ONLY:
        internal_hosts = {"host.docker.internal", "riob-proxy", "127.0.0.1", "localhost", "::1"}
        if not configured or configured_host in internal_hosts:
            return ""
        return configured
    if render_runtime and (not configured or configured_host == "host.docker.internal"):
        port = int(os.environ.get("RIOB_APP_PORT", "8898"))
        return f"http://127.0.0.1:{port}"
    return configured or "https://host.docker.internal:8899"


RIOB_BASE_URL = resolve_riob_base_url().rstrip("/")
RIOB_SSL_VERIFY = str(os.environ.get("RIOB_SSL_VERIFY", "0")).strip().lower() in {"1", "true", "yes", "sim", "on"}
RIOB_ROUTE_DEFAULTS = {
    "riob": "/",
    "riob-cameras": "/monitor/cameras/",
    "riob-telefonia": "/#comunicacao:telefonia",
    "riob-chat-ia": "/#agentia",
    "riob-chat": "/#comunicacao",
    "riob-email": "/gestor-emails/",
    "riob-esxi": "/monitor/esxi/",
    "riob-xml": "/importar-xml/",
}
LOCAL_RIOB_APPS = {
    "riob": {
        "cwd": APPS_DIR / "riob" / "source",
        "script": "server.py",
        "port": int(os.environ.get("RIOB_APP_PORT", "8898")),
        "startup_wait": float(os.environ.get("RIOB_STARTUP_WAIT", "180")),
        "env": {
            "APP_HOST": "127.0.0.1",
            "APP_PORT": os.environ.get("RIOB_APP_PORT", "8898"),
            "APP_HTTPS": "0",
            "RB_DATA_DIR": str(APPS_DIR / "riob" / "source"),
            "DB_HOST": os.environ.get("NS_DB_HOST", "mysql"),
            "DB_PORT": os.environ.get("NS_DB_PORT", "3306"),
            "DB_USER": os.environ.get("NS_DB_USER", "root"),
            "DB_PASSWORD": os.environ.get("NS_DB_PASSWORD", ""),
            "DB_NAME": os.environ.get("RIOB_DB_NAME", "riobranco"),
        },
    },
    "riob-cameras": {
        "cwd": APPS_DIR / "riob-cameras" / "source",
        "script": "server.py",
        "port": int(os.environ.get("RIOB_CAMERAS_PORT", "8894")),
        "env": {
            "APP_HOST": "127.0.0.1",
            "PORT": os.environ.get("RIOB_CAMERAS_PORT", "8894"),
            "CAMERAS_DATA_DIR": str(APPS_DIR / "riob-cameras" / "data"),
        },
    },
    "riob-esxi": {
        "cwd": APPS_DIR / "riob-esxi" / "source",
        "script": "app.py",
        "port": int(os.environ.get("RIOB_ESXI_PORT", "8895")),
        "env": {
            "FLASK_RUN_HOST": "127.0.0.1",
            "FLASK_RUN_PORT": os.environ.get("RIOB_ESXI_PORT", "8895"),
            "SECRET_KEY": os.environ.get("RIOB_ESXI_SECRET_KEY", "notechsoft-esxi"),
        },
    },
}
LOCAL_RIOB_ALIASES = {
    "riob-telefonia": ("riob", "#comunicacao:telefonia"),
    "riob-chat-ia": ("riob", "#agentia"),
    "riob-chat": ("riob", "#comunicacao"),
}
_local_riob_lock = threading.Lock()
_local_riob_procs = {}
_app_startup_errors = {}
MENU_SECTIONS = (
    "dashboards",
    "cadastros",
    "ponto",
    "automacao",
    "workflow",
    "compras",
    "estoque",
    "financeiro",
    "vendas",
    "relatorios",
    "import_export",
    "monitor",
    "gestao",
    "docs",
)
_automacao_lock = threading.Lock()
_automacao_proc = None
_nanoponto_lock = threading.Lock()
_nanoponto_proc = None
_zap_lock = threading.Lock()
_zap_proc = None
_nanostore_lock = threading.Lock()
_nanostore_proc = None
_finance_state_lock = threading.Lock()
_technology_probe_lock = threading.Lock()
_technology_scan_lock = threading.Lock()
_technology_speed_lock = threading.Lock()
_technology_monitor_lock = threading.Lock()
_technology_monitor_thread = None
_chamados_agenda_lock = threading.Lock()
_chamados_agenda_thread = None
_chamados_conky_lock = threading.Lock()
_chamados_conky_thread = None

TECH_ALERT_DEFAULT_TO = "solucoestecnologicasrenan@gmail.com"
TECH_ALERT_RESOURCES = {
    "CPU": ("cpuPct", "cpu_alerta_pct", "CPU", 90),
    "MEMORIA": ("memoryPct", "memoria_alerta_pct", "memória RAM", 90),
    "DISCO": ("diskPct", "disco_alerta_pct", "disco", 90),
    "REDE": ("networkPct", None, "uso da rede", 90),
    "INTERNET_QUEDA": ("internetDownState", None, "link de internet", 1),
    "LINK_LENTO": ("linkSlowState", None, "velocidade do link", 1),
    "GATEWAY_FALHA": ("gatewayFailureState", None, "gateway", 1),
    "LINK_USO": ("linkUsagePct", None, "ocupação estimada do link", 80),
}
TECH_ALERT_RESOURCE_CONFIG = {
    "CPU": "notifyCpu",
    "MEMORIA": "notifyMemory",
    "DISCO": "notifyDisk",
    "REDE": "notifyDeviceNetwork",
    "INTERNET_QUEDA": "notifyInternetDown",
    "LINK_LENTO": "notifyLinkSlow",
    "GATEWAY_FALHA": "notifyGateway",
    "LINK_USO": "notifyLinkUsage",
}


app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET") or "notechsoft-dev-secret"

DB_CONFIG = {
    "host": os.environ.get("NS_DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("NS_DB_PORT", "3307")),
    "user": os.environ.get("NS_DB_USER", "root"),
    "password": os.environ.get("NS_DB_PASSWORD", ""),
    "database": os.environ.get("NS_DB_NAME", "notechsoft"),
    "charset": "utf8mb4",
    "collation": "utf8mb4_unicode_ci",
    "connection_timeout": int(os.environ.get("NS_DB_CONNECT_TIMEOUT", "10")),
}


def load_cache_database_map():
    raw = str(os.environ.get("NS_CACHE_DATABASE_MAP") or "").strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"NS_CACHE_DATABASE_MAP invalido: {exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("NS_CACHE_DATABASE_MAP deve ser um objeto JSON")
    result = {}
    for client_id, database_name in payload.items():
        normalized_client = unicodedata.normalize("NFKD", str(client_id or "").strip().lower())
        safe_client = re.sub(
            r"[^a-z0-9]+",
            "-",
            normalized_client.encode("ascii", "ignore").decode("ascii"),
        ).strip("-")
        safe_database = str(database_name or "").strip()
        if not safe_client or not re.fullmatch(r"[A-Za-z0-9_]+", safe_database):
            raise RuntimeError("NS_CACHE_DATABASE_MAP contem cliente ou database invalido")
        result[safe_client] = safe_database
    return result


CACHE_DATABASE_MAP = load_cache_database_map()


def selected_cache_client_id():
    if not CLOUD_READ_ONLY or not CACHE_DATABASE_MAP:
        return ""
    selected = str(session.get("cache_client_id") or "") if has_request_context() else ""
    if selected in CACHE_DATABASE_MAP:
        return selected
    configured = re.sub(
        r"[^a-z0-9]+",
        "-",
        str(os.environ.get("NS_CACHE_DEFAULT_CLIENT") or "").strip().lower(),
    ).strip("-")
    if configured in CACHE_DATABASE_MAP:
        return configured
    return next(iter(CACHE_DATABASE_MAP))


def render_db_env_missing():
    return (
        os.environ.get("RENDER") == "true"
        and not os.environ.get("NS_DB_HOST")
        and DB_CONFIG["host"] == "127.0.0.1"
        and DB_CONFIG["port"] == 3307
    )

THEMES = [
    {
        "key": "rio_branco",
        "nome": "Rio Branco",
        "descricao": "Tema operacional laranja, claro e direto.",
        "enabled": True,
    },
    {
        "key": "autoblue",
        "nome": "AutoBlue",
        "descricao": "Tema azul baseado no visual da automacao.",
        "enabled": True,
    },
    {
        "key": "fin-blue",
        "nome": "Fin Blue",
        "descricao": "Tema azul escuro baseado no app financeiro.",
        "enabled": True,
    },
    {
        "key": "pontobege",
        "nome": "Ponto Bege",
        "descricao": "Tema bege baseado no app NanoPonto.",
        "enabled": True,
    },
    {
        "key": "zapgreen",
        "nome": "Zap Green",
        "descricao": "Tema verde escuro baseado no app Zap.",
        "enabled": True,
    },
    {
        "key": "pacsred",
        "nome": "PACS Red",
        "descricao": "Tema vermelho clinico baseado no RaioxPacs.",
        "enabled": True,
    },
]

_db_ready = False


def get_server_conn():
    cfg = DB_CONFIG.copy()
    cfg.pop("database", None)
    return mysql.connector.connect(**cfg)


def get_conn(database=None):
    cfg = DB_CONFIG.copy()
    selected_client = selected_cache_client_id()
    if database:
        cfg["database"] = str(database)
    elif selected_client:
        cfg["database"] = CACHE_DATABASE_MAP[selected_client]
    return mysql.connector.connect(**cfg)


def get_auth_conn():
    return mysql.connector.connect(**DB_CONFIG)


def ensure_mysql_database(database_name):
    database_name = str(database_name or "").strip()
    if not database_name:
        return
    if not re.fullmatch(r"[A-Za-z0-9_]+", database_name):
        raise ValueError(f"nome de banco invalido: {database_name}")

    conn = get_server_conn()
    cur = conn.cursor()
    cur.execute(
        f"CREATE DATABASE IF NOT EXISTS `{database_name}` "
        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
    )
    cur.close()
    conn.close()


def ensure_database():
    global _db_ready
    if _db_ready:
        return

    # O cache de nuvem deve ser preparado somente pelo processo unidirecional
    # executado no cliente. O Render nunca cria schema, semeia ou migra dados.
    if CLOUD_READ_ONLY:
        _db_ready = True
        return

    db_name = DB_CONFIG["database"]
    try:
        ensure_mysql_database(db_name)
    except mysql.connector.Error:
        raise

    conn = get_conn()
    cur = conn.cursor()
    # Cadastro inicial pertence apenas a instalacoes novas, nunca a reinicios.
    cur.execute("""
        SELECT 1 FROM information_schema.tables
        WHERE table_schema=DATABASE() AND table_name='tecnologia_dispositivos'
        LIMIT 1
    """)
    technology_inventory_exists = bool(cur.fetchone())
    schema = (BASE_DIR / "sql" / "schema.sql").read_text(encoding="utf-8")
    for statement in [s.strip() for s in schema.split(";") if s.strip()]:
        cur.execute(statement)

    technology_columns = {
        "enderecos_adicionais": "JSON NULL",
        "download_alerta_mbps": "DECIMAL(10,2) NOT NULL DEFAULT 50",
        "upload_alerta_mbps": "DECIMAL(10,2) NOT NULL DEFAULT 10",
        "cpu_alerta_pct": "DECIMAL(6,2) NOT NULL DEFAULT 90",
        "memoria_alerta_pct": "DECIMAL(6,2) NOT NULL DEFAULT 90",
        "disco_alerta_pct": "DECIMAL(6,2) NOT NULL DEFAULT 90",
        "trafego_alerta_mbps": "DECIMAL(10,2) NOT NULL DEFAULT 100",
        "snmp_community": "VARCHAR(160) NOT NULL DEFAULT ''",
        "snmp_port": "INT NOT NULL DEFAULT 161",
        "agente_porta": "INT NULL",
        "agente_path": "VARCHAR(120) NOT NULL DEFAULT '/metrics'",
        "interfaces_internet": "JSON NULL",
        "interfaces_rede_interna": "JSON NULL",
    }
    for column_name, column_ddl in technology_columns.items():
        cur.execute(f"SHOW COLUMNS FROM tecnologia_dispositivos LIKE '{column_name}'")
        if not cur.fetchone():
            cur.execute(f"ALTER TABLE tecnologia_dispositivos ADD COLUMN {column_name} {column_ddl}")

    technology_backup_columns = {
        "origens_path": "JSON NULL AFTER senha_variavel",
        "janelas_execucao": "JSON NULL AFTER horarios",
        "forcar_execucao_id": "VARCHAR(40) NOT NULL DEFAULT '' AFTER agente_versao",
        "forcar_execucao_em": "DATETIME(3) NULL AFTER forcar_execucao_id",
    }
    for column_name, column_ddl in technology_backup_columns.items():
        cur.execute(f"SHOW COLUMNS FROM tecnologia_backups LIKE '{column_name}'")
        if not cur.fetchone():
            cur.execute(f"ALTER TABLE tecnologia_backups ADD COLUMN {column_name} {column_ddl}")

    seed_rio_branco = configured_client_id() == "rio-branco"
    seed_technology_devices = seed_rio_branco and not technology_inventory_exists
    if seed_technology_devices:
        cur.executemany(
            """
            INSERT INTO tecnologia_dispositivos
                (nome, tipo, host, porta, sonda, localizacao, observacoes,
                 critico, ativo, latencia_alerta_ms, perda_alerta_pct)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1, %s, %s)
            """,
            (
                ("Link de internet", "INTERNET", "1.1.1.1", 443, "ICMP", "Internet", "Valida saída TCP, ICMP e resolução DNS.", 1, 80, 5),
                ("Roteador e DHCP", "ROTEADOR", "192.168.200.1", 80, "ICMP", "Rede principal", "Gateway e servidor DHCP da rede 192.168.200.0/24.", 1, 10, 2),
                ("Servidor Ubuntu", "SERVIDOR", "192.168.200.254", 443, "ICMP", "Servidor local", "Host do NanotechSoft e proxy HTTPS.", 1, 10, 2),
                ("Servidor Windows", "SERVIDOR", "192.168.200.121", 445, "ICMP", "Servidor local", "Valida disponibilidade do Windows e do serviço SMB.", 1, 10, 2),
                ("Impressora 138", "IMPRESSORA", "192.168.200.138", 9100, "ICMP", "A identificar", "Detectada com serviço de impressão RAW e LPD.", 0, 20, 5),
                ("Impressora 147", "IMPRESSORA", "192.168.200.147", 9100, "ICMP", "A identificar", "Detectada com serviço de impressão RAW e LPD.", 0, 20, 5),
                ("Impressora 196", "IMPRESSORA", "192.168.200.196", 9100, "ICMP", "A identificar", "Detectada com serviço de impressão RAW.", 0, 20, 5),
            ),
        )

    for seed in (
        ("Relógio ponto", "RELOGIO_PONTO", "192.168.200.110", None, "ICMP", "Rede principal", "Relógio ponto final 110.", 1, 20, 5),
        ("NVR", "NVR", "192.168.200.210", None, "ICMP", "Rede principal", "Gravador de câmeras final 210.", 1, 20, 5),
        ("PC DESKTOP-8VT53SS", "COMPUTADOR", "192.168.200.12", None, "ICMP", "Rede principal", "Windows 10 PC; nome NetBIOS DESKTOP-8VT53SS confirmado na varredura.", 0, 30, 5),
        ("PC RB02", "COMPUTADOR", "192.168.200.21", None, "ICMP", "Rede principal", "Windows 10 PC; nome NetBIOS RB02 confirmado na varredura.", 0, 30, 5),
        ("PC-03", "COMPUTADOR", "192.168.200.136", None, "ICMP", "Rede principal", "Windows 10 PC; nome NetBIOS PC-03 confirmado na varredura.", 0, 30, 5),
        ("PC Linux 184", "COMPUTADOR", "192.168.200.184", 22, "ICMP", "Rede principal", "Linux Debian; SSH e fabricante da placa Elitegroup confirmados na varredura.", 0, 30, 5),
        ("Notebook Renan", "NOTEBOOK", "192.168.200.122", None, "ICMP", "Rede principal", "Notebook Windows 11 informado; nome NetBIOS NOTEBOOK-RENAN confirmado na varredura.", 0, 30, 5),
        ("Notebook WHITEVENDAS", "NOTEBOOK", "192.168.200.197", None, "ICMP", "Rede principal", "Notebook Windows 10 informado; nome NetBIOS WHITEVENDAS confirmado na varredura.", 0, 30, 5),
    ):
        if not seed_technology_devices:
            continue
        cur.execute(
            """
            SELECT id FROM tecnologia_dispositivos
            WHERE host=%s
               OR JSON_SEARCH(enderecos_adicionais, 'one', %s, NULL, '$[*].host') IS NOT NULL
            LIMIT 1
            """,
            (seed[2], seed[2]),
        )
        if not cur.fetchone():
            cur.execute(
                """
                INSERT INTO tecnologia_dispositivos
                    (nome, tipo, host, porta, sonda, localizacao, observacoes,
                     critico, ativo, latencia_alerta_ms, perda_alerta_pct)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1, %s, %s)
                """,
                seed,
            )
            if seed[2] == "192.168.200.122":
                cur.execute(
                    """
                    UPDATE tecnologia_dispositivos
                    SET porta=9182, sonda='PROMETHEUS', agente_porta=9182,
                        agente_path='/metrics'
                    WHERE id=%s
                    """,
                    (int(cur.lastrowid),),
                )

    cur.execute("SHOW COLUMNS FROM portal_config LIKE 'logo_data'")
    if not cur.fetchone():
        cur.execute("ALTER TABLE portal_config ADD COLUMN logo_data MEDIUMTEXT NULL")
    cur.execute("SHOW COLUMNS FROM portal_config LIKE 'logo_url'")
    if not cur.fetchone():
        cur.execute("ALTER TABLE portal_config ADD COLUMN logo_url VARCHAR(2048) NOT NULL DEFAULT ''")

    cur.execute("SHOW COLUMNS FROM usuarios LIKE 'nanostore_perfil'")
    if not cur.fetchone():
        cur.execute(
            "ALTER TABLE usuarios ADD COLUMN nanostore_perfil VARCHAR(40) NOT NULL DEFAULT '' AFTER perfil"
        )

    admin_hash = generate_password_hash("admin")
    cur.execute("SELECT id FROM usuarios WHERE login=%s LIMIT 1", ("admin",))
    if not cur.fetchone():
        cur.execute(
            """
            INSERT INTO usuarios (nome, login, senha, perfil, ativo)
            VALUES (%s, %s, %s, %s, %s)
            """,
            ("Administrador", "admin", admin_hash, "admin", 1),
        )

    riob_hash = generate_password_hash("riob")
    cur.execute("SELECT id FROM usuarios WHERE login=%s LIMIT 1", ("riob",))
    riob_row = cur.fetchone()
    if seed_rio_branco and not riob_row:
        cur.execute(
            """
            INSERT INTO usuarios (nome, login, senha, perfil, ativo)
            VALUES (%s, %s, %s, %s, %s)
            """,
            ("Usuario RioB", "riob", riob_hash, "usuario", 1),
        )
        riob_user_id = int(cur.lastrowid)

    if seed_rio_branco and not riob_row:
        cur.execute(
            """
            INSERT INTO usuario_app_permissoes
                (usuario_id, app_key, recurso, permitido)
            VALUES (%s, %s, %s, %s)
            """,
            (riob_user_id, "riob", "*", 1),
        )

    for nome, login, senha in (
        ("Junior", "junior", "junior"),
        ("Rebeca", "rebeca", "rebeca"),
    ):
        if not seed_rio_branco:
            continue
        senha_hash = generate_password_hash(senha)
        cur.execute("SELECT id FROM usuarios WHERE login=%s LIMIT 1", (login,))
        usuario_row = cur.fetchone()
        if usuario_row:
            continue
        else:
            cur.execute(
                """
                INSERT INTO usuarios (nome, login, senha, perfil, ativo)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (nome, login, senha_hash, "usuario", 1),
            )
            usuario_id = int(cur.lastrowid)

        cur.execute(
            "DELETE FROM usuario_app_permissoes WHERE usuario_id=%s",
            (usuario_id,),
        )
        cur.execute(
            """
            INSERT INTO usuario_app_permissoes
                (usuario_id, app_key, recurso, permitido)
            VALUES (%s, %s, %s, %s)
            """,
            (usuario_id, "riob", "*", 1),
        )

    conn.commit()
    cur.close()
    conn.close()
    _db_ready = True


READ_ONLY_SESSION_PATHS = {"/api/login", "/api/logout"}


@app.before_request
def enforce_cloud_read_only():
    if not CLOUD_READ_ONLY:
        return None
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return None
    if request.path in READ_ONLY_SESSION_PATHS and request.method == "POST":
        return None
    return jsonify({
        "erro": "Este portal em nuvem e somente leitura. Realize alteracoes no deploy local pela Tailscale.",
        "code": "cloud_read_only",
    }), 403


@app.before_request
def bootstrap_request():
    if request.path.startswith("/static/") or request.path.startswith("/healthz"):
        return
    ensure_database()


@app.url_defaults
def version_navigation_assets(endpoint, values):
    if endpoint == "static" and values.get("filename") in {"app.js", "style.css", "menu-access.js"}:
        asset = BASE_DIR / "static" / values["filename"]
        values.setdefault("v", hashlib.sha256(asset.read_bytes()).hexdigest()[:16])


@app.after_request
def add_no_cache_headers(resp):
    if CLOUD_READ_ONLY:
        resp.headers["X-Nanotech-Read-Only"] = "1"
    if (
        request.path.startswith("/api/")
        or request.path.startswith("/apps/tecnologia/api/")
        or request.path.startswith("/apps/impressoras/api/")
        or request.path.startswith("/apps/chamados/api/")
        or request.path in {"/", "/login", "/config"}
        or (request.path.startswith("/apps/") and resp.mimetype == "text/html")
    ):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
    return resp


@app.route("/healthz")
def healthz():
    return jsonify({
        "ok": True,
        "deploymentMode": DEPLOY_MODE,
        "readOnly": CLOUD_READ_ONLY,
        "cacheProvider": CACHE_PROVIDER,
        "clientId": configured_client_id(),
    })


def _masked_host(value):
    host = str(value or "").strip()
    if not host:
        return ""
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
        parts = host.split(".")
        return f"{parts[0]}.{parts[1]}.x.x"
    labels = host.split(".")
    return f"***.{'.'.join(labels[-2:])}" if len(labels) > 2 else "***"


@app.route("/healthz/database")
def healthz_database():
    result = {
        "ok": False,
        "host": _masked_host(DB_CONFIG.get("host")),
        "port": DB_CONFIG.get("port"),
        "portal_schema": DB_CONFIG.get("database"),
        "riob_schema": os.environ.get("RIOB_DB_NAME", "riobranco"),
    }
    started = time.monotonic()
    try:
        with socket.create_connection(
            (DB_CONFIG["host"], int(DB_CONFIG["port"])),
            timeout=3,
        ):
            result["tcp"] = True
        cfg = dict(DB_CONFIG)
        cfg["connection_timeout"] = 5
        conn = mysql.connector.connect(**cfg)
        cur = conn.cursor()
        cur.execute("SELECT DATABASE()")
        result["connected_schema"] = (cur.fetchone() or [""])[0]
        if CLOUD_READ_ONLY:
            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema=DATABASE()
                  AND table_name IN ('usuarios', 'cloud_cache_status')
                """
            )
            tables = {row[0] for row in cur.fetchall()}
            result["cache_tables"] = sorted(tables)
            result["ok"] = "usuarios" in tables
        else:
            riob_schema = str(result["riob_schema"]).replace("`", "")
            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema=%s AND table_name IN ('fretes', 'veiculos')
                """,
                (riob_schema,),
            )
            tables = {row[0] for row in cur.fetchall()}
            result["riob_tables"] = sorted(tables)
            for table in ("fretes", "veiculos"):
                if table in tables:
                    cur.execute(f"SELECT COUNT(*) FROM `{riob_schema}`.`{table}`")
                    result[f"riob_{table}"] = int((cur.fetchone() or [0])[0])
            result["ok"] = {"fretes", "veiculos"}.issubset(tables)
        cur.close()
        conn.close()
    except Exception as exc:
        result["error_type"] = type(exc).__name__
        errno = getattr(exc, "errno", None)
        if errno is not None:
            result["error_code"] = errno
    result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return jsonify(result), (200 if result["ok"] else 503)


def cloud_cache_status_payload():
    now = dt.datetime.now(dt.timezone.utc)
    items = []
    errors = []
    targets = list(CACHE_DATABASE_MAP.items()) or [(configured_client_id() or "cache", DB_CONFIG["database"])]
    for configured_client, database_name in targets:
        try:
            conn = get_conn(database=database_name)
            cur = conn.cursor(dictionary=True)
            cur.execute(
                """
                SELECT client_id, dataset, row_count, source_snapshot_at, synced_at
                FROM cloud_cache_status
                ORDER BY client_id, dataset
                """
            )
            rows = cur.fetchall()
            cur.close()
            conn.close()
        except mysql.connector.Error as exc:
            errors.append({"clientId": configured_client, "errorType": type(exc).__name__})
            continue
        for row in rows:
            synced_at = row.get("synced_at")
            if isinstance(synced_at, dt.datetime):
                if synced_at.tzinfo is None:
                    synced_at = synced_at.replace(tzinfo=dt.timezone.utc)
                age_seconds = max(0, int((now - synced_at).total_seconds()))
                synced_value = synced_at.isoformat()
            else:
                age_seconds = None
                synced_value = str(synced_at or "")
            source_at = row.get("source_snapshot_at")
            items.append({
                "clientId": configured_client,
                "sourceClientId": row.get("client_id") or "",
                "dataset": row.get("dataset") or "",
                "rowCount": int(row.get("row_count") or 0),
                "sourceSnapshotAt": source_at.isoformat() if isinstance(source_at, dt.datetime) else str(source_at or ""),
                "syncedAt": synced_value,
                "ageSeconds": age_seconds,
                "fresh": age_seconds is not None and age_seconds <= CACHE_MAX_AGE_SECONDS,
            })
    return {
        "ok": bool(items) and not errors and all(item["fresh"] for item in items),
        "readOnly": CLOUD_READ_ONLY,
        "provider": CACHE_PROVIDER,
        "maxAgeSeconds": CACHE_MAX_AGE_SECONDS,
        "datasets": items,
        "errors": errors,
    }


@app.route("/healthz/cache")
def healthz_cache():
    try:
        payload = cloud_cache_status_payload()
    except mysql.connector.Error as exc:
        return jsonify({
            "ok": False,
            "readOnly": CLOUD_READ_ONLY,
            "provider": CACHE_PROVIDER,
            "errorType": type(exc).__name__,
        }), 503
    return jsonify(payload), (200 if payload["ok"] else 503)


# ---------------------------------------------------------------------------
# Utilitarios de dominio do portal
# ---------------------------------------------------------------------------
def as_bool(value, default=True):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "sim", "on"}


def public_user(row):
    return {
        "id": int(row["id"]),
        "nome": row.get("nome") or "",
        "login": row.get("login") or "",
        "perfil": row.get("perfil") or "admin",
        "nanostore_perfil": row.get("nanostore_perfil") or "",
    }


def user_is_admin(usuario):
    return (usuario or {}).get("perfil") == "admin"


def get_user_by_login(login):
    conn = get_auth_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT id, nome, login, senha, perfil, nanostore_perfil, ativo FROM usuarios WHERE login=%s LIMIT 1",
        (login,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row


def get_user_by_id(user_id):
    conn = get_auth_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT id, nome, login, perfil, nanostore_perfil, ativo FROM usuarios WHERE id=%s LIMIT 1",
        (user_id,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row


def get_config():
    try:
        conn = get_auth_conn()
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT * FROM portal_config WHERE id=1")
        row = cur.fetchone() or {"tema": "rio_branco"}
        cur.close()
        conn.close()
        return {"tema": row.get("tema") or "rio_branco", "logo_data": row.get("logo_data") or "",
                "logo_url": row.get("logo_url") or ""}
    except mysql.connector.Error:
        return {"tema": "rio_branco"}


def get_user_permissions(usuario):
    if not usuario or user_is_admin(usuario):
        return {}
    cache_key = str(usuario["id"])
    if has_request_context() and cache_key in getattr(g, "user_permissions", {}):
        return g.user_permissions[cache_key]
    conn = get_auth_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT app_key, recurso, permitido
        FROM usuario_app_permissoes
        WHERE usuario_id=%s AND (permitido=1 OR recurso LIKE 'menu:%%')
        """,
        (usuario["id"],),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    allowed = {}
    for row in rows:
        resource = row["recurso"]
        if not row.get("permitido", 1):
            resource = "!" + resource
        allowed.setdefault(row["app_key"], set()).add(resource)
    if has_request_context():
        if not hasattr(g, "user_permissions"):
            g.user_permissions = {}
        g.user_permissions[cache_key] = allowed
    return allowed


def can_access(usuario, app_key, recurso=None):
    if user_is_admin(usuario):
        return True
    allowed = get_user_permissions(usuario).get(app_key, set())
    if app_key == 'sistema' and recurso == 'logo' and menu_access.has_overrides(allowed):
        return menu_access.permitted({'url':'/config#logo','recurso':'logo'}, allowed)
    if "*" in allowed:
        return True
    return bool(recurso and recurso in allowed)


def allowed_resources_for_app(usuario, app_key):
    if user_is_admin(usuario):
        return ["*"]
    grants = get_user_permissions(usuario).get(app_key, set())
    resources = {key for key in grants if not key.startswith(('menu:', '!menu:'))}
    if menu_access.has_overrides(grants):
        for item in menu_access.entries(menu_manifest(app_key), configured_client_id()):
            if item['key'] in grants and item.get('recurso'):
                resources.add(item['recurso'])
    return sorted(resources)


def user_identity_headers_for_app(usuario, app_key):
    usuario = usuario or {}
    return {
        "X-Usuario-Id": str(usuario.get("id") or ""),
        "X-Usuario-Nome": usuario.get("nome") or usuario.get("login") or "",
        "X-Usuario-Login": usuario.get("login") or "",
        "X-Usuario-Perfil": usuario.get("perfil") or "usuario",
        "X-Usuario-Recursos": ",".join(allowed_resources_for_app(usuario, app_key)),
    }


def set_theme(theme_key):
    enabled_keys = {t["key"] for t in THEMES if t["enabled"]}
    if theme_key not in enabled_keys:
        theme_key = "rio_branco"
    conn = get_auth_conn()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO portal_config (id, tema)
        VALUES (1, %s)
        ON DUPLICATE KEY UPDATE tema=VALUES(tema)
        """,
        (theme_key,),
    )
    conn.commit()
    cur.close()
    conn.close()
    return theme_key


# ---------------------------------------------------------------------------
# Descoberta de apps e montagem dos menus dinamicos
# ---------------------------------------------------------------------------
def read_json_file(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def slugify(value):
    normalized = unicodedata.normalize("NFKD", str(value or "").strip().lower())
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    normalized = re.sub(r"[^a-z0-9]+", "-", normalized)
    return normalized.strip("-")


def configured_client_id():
    if RENDER_RUNTIME:
        return "cloud"
    for key in ("CLIENTE_DEPLOY_ID", "CLIENTE_ID", "NANOTECH_CLIENTE_ID"):
        value = os.environ.get(key)
        if value:
            return slugify(value)
    return ""


def client_contracts_updated_at():
    if not CLIENT_CONTRACTS_FILE.exists():
        return None
    return dt.datetime.fromtimestamp(CLIENT_CONTRACTS_FILE.stat().st_mtime, dt.timezone.utc).isoformat()


def normalize_client_module(raw_module):
    if isinstance(raw_module, str):
        raw_module = {"slug": raw_module}
    if not isinstance(raw_module, dict):
        return None
    slug = slugify(raw_module.get("slug") or raw_module.get("id") or raw_module.get("app_key") or raw_module.get("nome"))
    if not slug:
        return None
    return {
        "slug": slug,
        "nome": str(raw_module.get("nome") or raw_module.get("name") or slug).strip(),
        "descricao": str(raw_module.get("descricao") or raw_module.get("description") or "").strip(),
        "href": str(raw_module.get("href") or raw_module.get("url") or "").strip(),
        "hrefEnv": str(raw_module.get("hrefEnv") or raw_module.get("urlEnv") or "").strip(),
        "status": str(raw_module.get("status") or "contratado").strip() or "contratado",
    }


def normalize_client_contract(raw_client, index=0):
    if not isinstance(raw_client, dict):
        return None
    nome = str(raw_client.get("nome") or raw_client.get("name") or "").strip()
    client_id = slugify(raw_client.get("id") or raw_client.get("slug") or nome)
    if not nome or not client_id:
        return None
    modules = []
    for raw_module in raw_client.get("modules") or raw_client.get("modulos") or []:
        module = normalize_client_module(raw_module)
        if module:
            modules.append(module)
    return {
        "id": client_id,
        "nome": nome,
        "status": str(raw_client.get("status") or "ativo").strip() or "ativo",
        "databaseKey": str(
            raw_client.get("databaseKey")
            or raw_client.get("database")
            or raw_client.get("dbKey")
            or raw_client.get("banco")
            or ""
        ).strip(),
        "observacao": str(raw_client.get("observacao") or raw_client.get("notes") or "").strip(),
        "allModules": as_bool(raw_client.get("allModules", raw_client.get("todosModulos")), False),
        "modules": modules,
        "ordem": int(raw_client.get("ordem") or raw_client.get("order") or index),
    }


def normalize_client_contracts(payload):
    source = payload if isinstance(payload, dict) else {}
    raw_clients = source.get("clients") or source.get("clientes") or []
    clients = []
    seen = set()
    for index, raw_client in enumerate(raw_clients if isinstance(raw_clients, list) else []):
        client = normalize_client_contract(raw_client, index)
        if not client or client["id"] in seen:
            continue
        seen.add(client["id"])
        clients.append(client)
    clients.sort(key=lambda item: (item["ordem"], item["nome"].lower()))
    return {"clients": clients}


def read_client_contracts():
    if not CLIENT_CONTRACTS_FILE.exists():
        return {"clients": []}
    return normalize_client_contracts(read_json_file(CLIENT_CONTRACTS_FILE, {}))


def serialize_client_contracts(state):
    clients = []
    for client in state.get("clients", []):
        item = {
            "id": client["id"],
            "nome": client["nome"],
            "status": client["status"],
            "databaseKey": client["databaseKey"],
            "observacao": client["observacao"],
            "allModules": client["allModules"],
            "modules": [
                {key: value for key, value in module.items() if value not in ("", None)}
                for module in client["modules"]
            ],
        }
        clients.append({key: value for key, value in item.items() if value not in ("", None)})
    return {"clients": clients}


def write_client_contracts(value):
    state = normalize_client_contracts(value)
    CLIENT_CONTRACTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CLIENT_CONTRACTS_FILE.with_name(f"{CLIENT_CONTRACTS_FILE.name}.tmp")
    tmp_path.write_text(json.dumps(serialize_client_contracts(state), ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(CLIENT_CONTRACTS_FILE)
    return state


def active_client_contract():
    state = read_client_contracts()
    client_id = configured_client_id()
    if client_id:
        return next((client for client in state["clients"] if client["id"] == client_id), None)
    return state["clients"][0] if state["clients"] else None


def apps_liberados_keys():
    if not ALLOWED_APPS_FILE.exists():
        return None
    keys = set()
    for raw in ALLOWED_APPS_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        keys.add(slugify(line))
    return keys


def normalize_app(item, origem="filesystem"):
    key = str(item.get("app_key") or item.get("key") or "").strip()
    nome = str(item.get("nome") or item.get("name") or key).strip()
    if not key or not nome:
        return None
    return {
        "app_key": key,
        "nome": nome,
        "descricao": str(item.get("descricao") or item.get("description") or "").strip(),
        "url": str(item.get("url") or "").strip() or f"/apps/{key}",
        "standalone_url": str(item.get("standalone_url") or item.get("original_url") or "").strip(),
        "icone": str(item.get("icone") or item.get("icon") or "grid").strip(),
        "ordem": int(item.get("ordem") or item.get("order") or 100),
        "ativo": as_bool(item.get("ativo"), True),
        "origem": origem,
        "temas": item.get("temas") or item.get("themes") or [],
        "menu_groups": item.get("menu_groups") or {},
        "config_groups": item.get("config_groups") or {},
        "menu_profiles": item.get("menu_profiles") or {},
        "access_resources": item.get("access_resources") or [],
        "workflow_cards": item.get("workflow_cards") or [],
        "source_dir": str(item.get("source_dir") or "").strip(),
    }


def menu_display_name(item, app_name, section=""):
    nome = str(item.get("nome") or "").strip()
    if not nome:
        return app_name

    # O submenu ja informa a area funcional. Remove o nome do app e termos
    # genericos repetidos para produzir itens curtos: em "Dashboards",
    # "Dashboard Financeiro" vira "Financeiro" e "Painel RioB" vira "RioB".
    short_name = re.sub(re.escape(app_name), "", nome, flags=re.I)
    short_name = re.sub(r"\s*[-–—:/|]\s*", " ", short_name)
    short_name = re.sub(r"\s+", " ", short_name).strip()
    generic_by_section = {
        "dashboards": {"dashboard", "painel"},
        "cadastros": {"cadastro", "cadastros"},
        "workflow": {"workflow", "kanban", "fluxo"},
        "compras": {"compra", "compras"},
        "estoque": {"estoque", "estoques"},
        "financeiro": {"financeiro", "financas", "finanças"},
        "vendas": {"venda", "vendas"},
        "relatorios": {"relatorio", "relatorios", "relatório", "relatórios"},
        "import_export": {"import export", "importacao", "importação", "exportacao", "exportação"},
        "config": {"config", "configuracao", "configuração", "configuracoes", "configurações"},
    }
    if not short_name or short_name.casefold() in {
        value.casefold() for value in generic_by_section.get(section, set())
    }:
        return app_name
    return short_name


def current_theme_key():
    return str(get_config().get("tema") or "rio_branco")


def standalone_theme_assets():
    theme = current_theme_key()
    return f"""
<link rel="stylesheet" href="/static/style.css">
<style>
body.theme-rio_branco {{
  --bg: #f4f6f9;
  --panel: #ffffff;
  --panel2: #ffffff;
  --text: #263238;
  --accent2: #c66900;
  --shadow: 0 2px 8px rgba(15, 23, 42, 0.08);
  --radius: 8px;
}}
body.theme-autoblue {{
  --bg: #f4f8fd;
  --panel: #ffffff;
  --panel2: #eef6ff;
  --text: #263238;
  --accent2: #004c99;
  --shadow: 0 2px 8px rgba(0, 51, 102, 0.10);
  --radius: 8px;
}}
body.theme-fin-blue {{
  --bg: #0b1020;
  --panel: #111a33;
  --panel2: #0f1730;
  --text: #e8ecff;
  --accent2: #60a5fa;
  --shadow: 0 12px 40px rgba(0, 0, 0, 0.35);
  --radius: 8px;
}}
body.theme-pontobege {{
  --bg: #f5efe4;
  --panel: rgba(255, 252, 245, 0.96);
  --panel2: #fffaf1;
  --text: #183237;
  --accent2: #bb5b2a;
  --shadow: 0 18px 40px rgba(47, 55, 45, 0.12);
  --radius: 8px;
}}
body.theme-zapgreen {{
  --bg: #07111f;
  --panel: rgba(14, 24, 42, 0.92);
  --panel2: #0d1727;
  --text: #e5eefc;
  --accent2: #25d366;
  --shadow: 0 24px 80px rgba(0, 0, 0, 0.35);
  --radius: 8px;
}}
body.theme-pacsred {{
  --bg: #f6f7f9;
  --panel: rgba(255, 255, 255, 0.96);
  --panel2: #fff1f2;
  --text: #2d3038;
  --accent2: #8f1d2c;
  --shadow: 0 18px 42px rgba(143, 29, 44, 0.12);
  --radius: 8px;
}}
body[class*="theme-"] {{
  --card: var(--panel);
  --btn: var(--accent);
  --btn-hover: var(--accent-dark);
  --bg-2: var(--panel2);
  background: var(--bg);
  color: var(--text);
}}
body[class*="theme-"] .topbar,
body[class*="theme-"] .card,
body[class*="theme-"] .modalCard,
body[class*="theme-"] .modalBox,
body[class*="theme-"] .statusBox,
body[class*="theme-"] .previewBox,
body[class*="theme-"] .sectionBox,
body[class*="theme-"] .diagItem,
body[class*="theme-"] .kpi,
body[class*="theme-"] .item {{
  background: var(--panel);
  border-color: var(--line);
  color: var(--text);
}}
body[class*="theme-"] .sidebar,
body[class*="theme-"] th,
body[class*="theme-"] button,
body[class*="theme-"] .tab.active,
body[class*="theme-"] .btn.primary {{
  background: var(--accent);
  color: #fff;
}}
body[class*="theme-"] .sidebar a:hover,
body[class*="theme-"] button:hover {{
  background: var(--accent-dark);
}}
body[class*="theme-"] button.btn-danger {{
  background: var(--danger);
}}
body[class*="theme-"] button.btn-danger:hover {{
  background: var(--danger);
  filter: brightness(.88);
}}
body[class*="theme-"] .sidebar .menu-section,
body[class*="theme-"] .muted,
body[class*="theme-"] .subtitle,
body[class*="theme-"] .tag-bits {{
  color: var(--muted);
}}
body[class*="theme-"] .tab,
body[class*="theme-"] .btn,
body[class*="theme-"] input,
body[class*="theme-"] select,
body[class*="theme-"] textarea {{
  border-color: var(--line);
}}

/* RioB: adapta o workflow, que originalmente usa cores fixas, ao tema do portal. */
body[class*="theme-"] .menu {{
  background: var(--menu);
}}
body[class*="theme-"] .menu-item:hover {{
  background: var(--menu-hover);
}}
body[class*="theme-"] .menu-item.active {{
  background: var(--menu-active);
}}
body[class*="theme-"] #fretes {{
  color: var(--text);
}}
body[class*="theme-"] #fretes .kanban-col {{
  background: var(--panel2);
  border: 1px solid var(--line);
  color: var(--text);
  box-shadow: var(--shadow);
}}
body[class*="theme-"] #fretes .kanban-col.highlight {{
  background: var(--accent-soft);
  border-color: var(--accent);
}}
body[class*="theme-"] #fretes .card {{
  background: var(--panel);
  border: 1px solid var(--line);
  color: var(--text);
  box-shadow: var(--shadow);
}}
body[class*="theme-"] #fretes .card-info,
body[class*="theme-"] #fretes .details {{
  background: var(--panel2);
  border-color: var(--line);
  color: var(--text);
}}
body[class*="theme-"] #fretes input,
body[class*="theme-"] #fretes select,
body[class*="theme-"] #fretes textarea {{
  background: var(--panel2);
  border-color: var(--line);
  color: var(--text);
}}
body[class*="theme-"] #fretes .kanban-scrollbar {{
  background: var(--panel);
  border-color: var(--line);
}}
body[class*="theme-"] #fretes .kanban::-webkit-scrollbar-thumb,
body[class*="theme-"] #fretes .kanban-scrollbar::-webkit-scrollbar-thumb {{
  background: var(--accent);
}}
</style>
<script>window.NOTECHSOFT_THEME = {json.dumps(theme)};</script>
"""


def inject_before_body_close(document, snippet):
    if not snippet:
        return document
    match = re.search(r"</body\s*>", document, flags=re.I)
    if not match:
        return document + "\n" + snippet
    return document[: match.start()] + snippet + "\n" + document[match.start() :]


def apply_standalone_theme(document):
    theme = current_theme_key()
    if "</head>" in document:
        document = document.replace("</head>", standalone_theme_assets() + "\n</head>", 1)
    else:
        document = standalone_theme_assets() + document

    body_match = re.search(r"<body([^>]*)>", document, flags=re.I)
    if not body_match:
        return document
    attrs = body_match.group(1)
    class_match = re.search(r'class=(["\'])(.*?)\1', attrs, flags=re.I | re.S)
    if class_match:
        classes = class_match.group(2).split()
        classes = [item for item in classes if not item.startswith("theme-")]
        classes.append(f"theme-{theme}")
        new_attrs = (
            attrs[: class_match.start()]
            + f'class="{html_lib.escape(" ".join(classes))}"'
            + attrs[class_match.end() :]
        )
    else:
        new_attrs = attrs + f' class="theme-{html_lib.escape(theme)}"'
    return document[: body_match.start()] + f"<body{new_attrs}>" + document[body_match.end() :]


def allowed_app_keys():
    """Retorna os apps liberados para o deploy atual."""
    client_id = configured_client_id()
    if not client_id:
        return apps_liberados_keys()

    client = active_client_contract()
    if client is None:
        return set()
    if client.get("allModules"):
        return None
    return {module["slug"] for module in client.get("modules") or [] if module.get("status") != "importar"}


def resolved_module_href(module):
    env_name = str(module.get("hrefEnv") or "").strip()
    if env_name:
        return str(os.environ.get(env_name) or "").strip()
    return str(module.get("href") or "").strip()


def active_external_apps():
    client = active_client_contract()
    if not client:
        return []
    apps = []
    for module in client.get("modules") or []:
        if str(module.get("status") or "").lower() != "externo":
            continue
        href = resolved_module_href(module)
        configured = bool(href)
        if not configured:
            # O modulo contratado deve continuar visivel ao administrador para
            # diferenciar "nao contratado" de "URL ainda nao configurada".
            # A rota generica exibe o aviso local e nunca tenta acessar a rede
            # do ambiente externo.
            href = f"/apps/{module['slug']}"
        description = module.get("descricao") or "Modulo mantido em deploy proprio."
        if not configured:
            description = f"{description} URL externa ainda nao configurada neste ambiente."
        app_item = normalize_app(
            {
                "app_key": module["slug"],
                "nome": module.get("nome") or module["slug"],
                "descricao": description,
                "url": href,
                "standalone_url": href,
                "icone": "external-link",
                "ordem": 900,
                "ativo": True,
            },
            "externo",
        )
        if app_item:
            apps.append(app_item)
    return apps


def filesystem_apps():
    """Carrega manifests de apps em apps/manifest.json e apps/*/app.json."""
    apps = []
    root_manifest = read_json_file(APPS_DIR / "manifest.json", [])
    if isinstance(root_manifest, list):
        for item in root_manifest:
            app_item = normalize_app(item, "manifest")
            if app_item:
                apps.append(app_item)

    for child in sorted(APPS_DIR.iterdir() if APPS_DIR.exists() else []):
        manifest = child / "app.json"
        if child.is_dir() and manifest.exists():
            app_item = normalize_app(read_json_file(manifest, {}), "filesystem")
            if app_item:
                apps.append(app_item)
    return apps


def database_apps():
    try:
        conn = get_conn()
        cur = conn.cursor(dictionary=True)
        cur.execute(
            """
            SELECT app_key, nome, descricao, url, icone, ativo, ordem, origem
            FROM installed_apps
            ORDER BY ordem, nome
            """
        )
        rows = cur.fetchall()
        cur.close()
        conn.close()
        return [normalize_app(row, row.get("origem") or "database") for row in rows]
    except mysql.connector.Error:
        return []


def all_portal_apps():
    merged = {}
    for item in database_apps() + filesystem_apps():
        if item and item["ativo"]:
            merged[item["app_key"]] = item
    return sorted(merged.values(), key=lambda x: (x["ordem"], x["nome"].lower()))


def list_apps():
    allowed = allowed_app_keys()
    merged = {
        item["app_key"]: item
        for item in all_portal_apps()
        if allowed is None or item["app_key"] in allowed
    }
    for item in active_external_apps():
        merged[item["app_key"]] = item
    return sorted(merged.values(), key=lambda item: (item["ordem"], item["nome"].lower()))


def app_catalog():
    catalog = {}
    for app_item in all_portal_apps():
        catalog[app_item["app_key"]] = {
            "slug": app_item["app_key"],
            "nome": app_item["nome"],
            "descricao": app_item["descricao"],
            "href": app_item.get("standalone_url") or app_item["url"],
            "status": "disponivel",
        }
    return catalog


def enrich_client_module(module, catalog):
    catalog_item = catalog.get(module["slug"], {})
    return {
        "slug": module["slug"],
        "nome": module["nome"] or catalog_item.get("nome") or module["slug"],
        "descricao": module["descricao"] or catalog_item.get("descricao") or "",
        "href": resolved_module_href(module) or catalog_item.get("href") or "",
        "hrefEnv": module.get("hrefEnv") or "",
        "status": module["status"] or "contratado",
    }


def client_contracts_payload():
    state = read_client_contracts()
    catalog = app_catalog()
    for client in state["clients"]:
        for module in client["modules"]:
            if module["slug"] not in catalog:
                catalog[module["slug"]] = {
                    "slug": module["slug"],
                    "nome": module["nome"] or module["slug"],
                    "descricao": module["descricao"],
                    "href": module["href"],
                    "status": module["status"],
                }

    clients = []
    for client in state["clients"]:
        if client["allModules"]:
            modules_by_slug = {
                module["slug"]: {**module, "status": "contratado"}
                for module in catalog.values()
                if module.get("href")
            }
            for module in client["modules"]:
                if module.get("status") == "externo":
                    modules_by_slug[module["slug"]] = enrich_client_module(module, catalog)
            modules = list(modules_by_slug.values())
        else:
            modules = [enrich_client_module(module, catalog) for module in client["modules"]]
        clients.append(
            {
                "id": client["id"],
                "nome": client["nome"],
                "status": client["status"],
                "databaseKey": client["databaseKey"],
                "observacao": client["observacao"],
                "allModules": client["allModules"],
                "modules": modules,
            }
        )

    selected_id = configured_client_id()
    active = next((client for client in clients if client["id"] == selected_id), None) if selected_id else (clients[0] if clients else None)
    missing = bool(selected_id and active is None)
    return {
        "clients": clients,
        "catalog": list(catalog.values()),
        "activeClient": active,
        "activeClientId": active["id"] if active else "",
        "configuredClientId": selected_id,
        "configuredClientMissing": missing,
        "selectedByEnv": bool(selected_id),
        "source": {"type": "file", "path": CLIENT_CONTRACTS_FILE.name},
        "updatedAt": client_contracts_updated_at(),
    }


def find_client_index(state, client_id):
    safe_id = slugify(client_id)
    for index, client in enumerate(state["clients"]):
        if client["id"] == safe_id:
            return index
    return -1


def normalize_single_client(payload):
    client = normalize_client_contract(payload)
    if not client:
        raise ValueError("informe nome e ID validos do cliente")
    return client


def create_client_contract(payload):
    state = read_client_contracts()
    client = normalize_single_client(payload)
    if find_client_index(state, client["id"]) >= 0:
        raise ValueError("cliente ja cadastrado")
    state["clients"].append(client)
    write_client_contracts(state)


def update_client_contract(client_id, payload):
    state = read_client_contracts()
    index = find_client_index(state, client_id)
    if index < 0:
        raise LookupError("cliente nao encontrado")
    data = payload if isinstance(payload, dict) else {}
    data.setdefault("id", state["clients"][index]["id"])
    client = normalize_single_client(data)
    duplicate_index = find_client_index(state, client["id"])
    if duplicate_index >= 0 and duplicate_index != index:
        raise ValueError("ja existe outro cliente com este ID")
    state["clients"][index] = client
    write_client_contracts(state)


def delete_client_contract(client_id):
    state = read_client_contracts()
    index = find_client_index(state, client_id)
    if index < 0:
        raise LookupError("cliente nao encontrado")
    del state["clients"][index]
    write_client_contracts(state)


def app_visible_to_user(app_item, usuario):
    if user_is_admin(usuario):
        return True
    permissions = get_user_permissions(usuario).get(app_item["app_key"], set())
    if menu_access.has_overrides(permissions):
        manifest = app_item if 'menu_groups' in app_item else menu_manifest(app_item['app_key'])
        items = menu_access.entries(manifest, configured_client_id())
        if items:
            return any(menu_access.permitted(item, permissions) for item in items)
    return any(not key.startswith('!menu:') for key in permissions)


def menu_manifest(app_key):
    """Versioned manifests also resolve access before rendering the app shell."""
    if not re.fullmatch(r'[a-z0-9-]+', app_key):
        return {}
    return system_manifest() if app_key == 'sistema' else read_json_file(BASE_DIR / 'apps' / app_key / 'app.json', {})


def menu_navigation_access(usuario, url):
    path = urllib.parse.urlsplit(url).path
    key = path.split('/')[2] if path.startswith(('/apps/', '/workflow/')) else 'sistema'
    items = menu_access.entries(menu_manifest(key), configured_client_id())
    candidates = menu_access.page_candidates(url, items)
    if not candidates:
        return None
    grants = get_user_permissions(usuario).get(key, set())
    return any(menu_access.permitted(item, grants, user_is_admin(usuario)) for item in candidates)


def menu_access_state(usuario, apps):
    if user_is_admin(usuario):
        return []
    permissions = get_user_permissions(usuario)
    return [{'url': entry['url'], 'allowed': menu_access.permitted(entry, permissions.get(item['app_key'], set()))}
            for item in [*apps, system_manifest()]
            for entry in menu_access.entries(item, configured_client_id())]


def enforce_individual_menu_access(usuario, app_key, path=None, full_path=None):
    """Checks explicit item choices before legacy module permissions."""
    if user_is_admin(usuario):
        return None
    grants = get_user_permissions(usuario).get(app_key, set())
    if not menu_access.has_overrides(grants):
        return None
    items = menu_access.entries(menu_manifest(app_key), configured_client_id())
    path = path or request.path
    full_path = full_path or request.full_path
    if app_key == 'zap' and path.replace('/original', '', 1) in {'/apps/zap/api/settings', '/apps/zap/api/settings/bulk'}:
        payload = request.get_json(silent=True) or {}
        keys = payload.get('settings', {}) if path.endswith('/bulk') else [str(payload.get('key') or '')]
        if not isinstance(keys, (dict, list)):
            return False
        return all(menu_navigation_access(usuario, menu_access.zap_setting_destination(key)) is True for key in keys)
    targets = menu_access.api_destinations(app_key, path, request.method, request.args)
    candidates = [item for item in items if menu_access.destination(item['url']) in {menu_access.destination(url) for url in targets}]
    if not targets and '/api/' not in path:
        candidates = menu_access.page_candidates(full_path, items)
        # Hash-based apps must serve a shell; the APIs and hash guard protect tasks.
        if path.rstrip('/') in {'/apps/riob', '/apps/riob/embed', '/apps/tecnologia', '/config'}:
            candidates = []
    if not candidates:
        return None
    if any(menu_access.permitted(item, grants) for item in candidates):
        return True
    return False


PUBLIC_APP_PATH_PREFIXES = (
    "/apps/zap/webhooks/whatsapp",
    "/apps/zap/public/uploads/",
    "/apps/tecnologia/api/backup/agent/",
)


@app.before_request
def enforce_app_permission():
    path = request.path
    system_targets = {'/api/config/theme':'/config#temas', '/api/config/logo':'/config#logo',
                      '/api/backup/export':'/config#backup', '/api/backup/import':'/config#backup'}
    if path in system_targets or path.startswith('/workflow/'):
        usuario = current_user_or_logout()
        if usuario and menu_navigation_access(usuario, system_targets.get(path, path)) is False:
            return jsonify({'erro':'item do menu nao liberado para este usuario'}), 403
    if configured_client_id() == "rio-branco" and path.startswith("/api/finance/"):
        deployed = allowed_app_keys()
        if deployed is not None and "financeiro" not in deployed:
            return jsonify({"erro": "app nao habilitado neste deploy"}), 404
    if not path.startswith("/apps/"):
        return None
    if any(path == prefix.rstrip("/") or path.startswith(prefix) for prefix in PUBLIC_APP_PATH_PREFIXES):
        return None

    app_key = path.removeprefix("/apps/").split("/", 1)[0].strip()
    if not app_key:
        return None

    # O codigo global permanece no repositorio central, mas cada deploy so pode
    # servir os modulos do seu contrato. Esta verificacao vem antes da permissao
    # do usuario para impedir que ate um administrador ative um app de outro
    # cliente digitando a URL diretamente.
    deployment_apps = allowed_app_keys()
    if deployment_apps is not None and app_key not in deployment_apps:
        return jsonify({"erro": "app nao habilitado neste deploy"}), 404
    if app_key == "riob" and deployment_apps is not None and configured_client_id() == "rio-branco":
        for monitor, module in (("cameras", "riob-cameras"), ("esxi", "riob-esxi")):
            prefix = f"/apps/riob/monitor/{monitor}"
            if (path == prefix or path.startswith(prefix + "/")) and module not in deployment_apps:
                return jsonify({"erro": "modulo nao habilitado neste deploy"}), 404

    usuario = current_user_or_logout()
    if not usuario:
        if path.startswith(("/apps/tecnologia/api/", "/apps/impressoras/api/", "/apps/chamados/api/")):
            return jsonify({"erro": "login necessário"}), 401
        return redirect(url_for("login_page"))
    if not app_visible_to_user({"app_key": app_key}, usuario):
        return jsonify({"erro": "app nao liberado para este usuario"}), 403

    if (path == "/apps/tecnologia/api/network/scan"
            and not can_access(usuario, "tecnologia", "rede_scan")):
        return jsonify({"erro": "varredura de rede nao liberada para este usuario"}), 403
    menu_allowed = enforce_individual_menu_access(usuario, app_key)
    for alias, target_app, target in (
        ('/apps/riob/gestor-emails', 'riob-email', '/apps/riob-email/riob'),
        ('/apps/riob/importar-xml', 'riob-xml', '/apps/riob-xml/riob'),
        ('/apps/riob/monitor/automacao', 'automacao', '/apps/automacao'),
    ):
        if path == alias or path.startswith(alias + '/'):
            canonical = target + path[len(alias):]
            alias_allowed = enforce_individual_menu_access(usuario, target_app, canonical,
                canonical + ('?' + request.query_string.decode() if request.query_string else ''))
            if alias_allowed is False:
                return jsonify({'erro':'item do menu nao liberado para este usuario'}), 403
    if menu_allowed is False:
        return jsonify({"erro": "item do menu nao liberado para este usuario"}), 403
    if menu_allowed is True:
        if (app_key == 'riob' and '/api/estoque/contagens/' in path and request.method == 'POST'
                and not can_access(usuario, 'riob', 'estoque_contagem_finalizar')):
            return jsonify({'erro':'recurso nao liberado para este usuario'}), 403
        return None

    # O backup novo tem concessao propria, inclusive pelo caminho embarcado.
    if path.startswith("/apps/riob/gestor-emails/backup") and not can_access(usuario, "riob-email", "backup"):
        return jsonify({"erro": "recurso nao liberado para este usuario"}), 403

    if not user_is_admin(usuario):
        recursos = get_user_permissions(usuario).get(app_key, set())
        if "*" not in recursos:
            if path.startswith("/apps/chamados/api/services-report/") and "servicos" not in recursos:
                return jsonify({"erro": "relatório não liberado para este usuário"}), 403
            if app_key == "automacao":
                relative_automation = path.removeprefix("/apps/automacao").removeprefix("/original").strip("/")
                if relative_automation in {"arduino", "api/arduino"}:
                    automation_allowed = "arduino" in recursos
                elif relative_automation == "documentacao/cadastrar":
                    automation_allowed = "documentos_cadastrar" in recursos
                elif request.method in {"GET", "HEAD"} and (
                    relative_automation == "documentacao"
                    or relative_automation.startswith(("documentacao/", "static/documentos/"))
                ):
                    automation_allowed = bool(recursos & {"documentos", "documentos_cadastrar"})
                else:
                    automation_allowed = False
                if not automation_allowed:
                    return jsonify({"erro": "recurso nao liberado para este usuario"}), 403
            if app_key == "tecnologia" and path.startswith("/apps/tecnologia/api/"):
                technology_api = path.removeprefix("/apps/tecnologia/api/")
                if technology_api == "network" or technology_api.startswith("network/"):
                    required_technology = {"rede"}
                elif technology_api.startswith("backup/"):
                    required_technology = {"backup"}
                elif technology_api.startswith("alerts/"):
                    required_technology = {"config"}
                elif technology_api in {"history", "speed-history", "link-usage-history"}:
                    required_technology = {"historico"}
                elif technology_api == "overview":
                    # Dependencia de leitura das telas de rede, sem liberar backup.
                    required_technology = {"dashboard", "equipamentos", "historico", "config"}
                elif technology_api.startswith("sensors/"):
                    required_technology = {"dashboard", "equipamentos"}
                elif technology_api.startswith("devices/") and technology_api.endswith("/print-usage"):
                    required_technology = {"dashboard", "equipamentos", "historico"}
                elif technology_api.startswith(("devices", "discover-")):
                    required_technology = {"equipamentos"}
                else:
                    required_technology = {"dashboard"}
                if not required_technology.intersection(recursos):
                    return jsonify({"erro": "recurso nao liberado para este usuario"}), 403
            if app_key == "impressoras" and path.startswith("/apps/impressoras/api/"):
                printer_api = path.removeprefix("/apps/impressoras/api/")
                if printer_api == "overview":
                    required_printers = {"fila", "monitor", "gerenciar"}
                elif printer_api == "jobs" and request.method in {"GET", "HEAD"} and request.args.get("scope") == "all":
                    required_printers = {"historico"}
                elif printer_api == "user-links" or printer_api.startswith("user-links/"):
                    required_printers = {"gerenciar"}
                elif printer_api.startswith("printers/"):
                    required_printers = {"gerenciar"}
                elif printer_api.startswith("jobs"):
                    required_printers = {"fila", "gerenciar"}
                else:
                    required_printers = set()
                if not required_printers.intersection(recursos):
                    return jsonify({"erro": "recurso nao liberado para este usuario"}), 403
            if app_key == "zap":
                relative_zap = path.removeprefix("/apps/zap").removeprefix("/original").strip("/")
                required_zap = "workflow"
                if relative_zap.startswith(("settings", "api/settings", "api/config", "api/users", "api/database", "api/integrations", "api/reminders")):
                    required_zap = "settings"
                elif relative_zap.startswith(("calendar", "agenda", "api/agenda")):
                    required_zap = "agenda"
                elif relative_zap.startswith("docs"):
                    required_zap = "docs"
                if not relative_zap.startswith("static/") and required_zap not in recursos:
                    return jsonify({"erro": "recurso nao liberado para este usuario"}), 403
            if app_key == "riob-email":
                relative_email = path.removeprefix("/apps/riob-email").removeprefix("/riob").strip("/")
                required_email = "backup" if relative_email == "backup" or relative_email.startswith("backup/") else "operacao"
                if required_email not in recursos:
                    return jsonify({"erro": "recurso nao liberado para este usuario"}), 403
            view = request.args.get("view")
            required_view = ({
                "dashboard": "dashboard",
                "imports": "importar",
                "details": "analise",
                "compare": "comparativo",
                "sales": "transacoes",
                "taxpanel": "tributos",
                "groups": "grupos",
                "settings": "config",
            }.get(view, view) if app_key == "sped" else view)
            if required_view and required_view not in recursos:
                return jsonify({"erro": "funcao nao liberada para este usuario"}), 403
            if app_key == "riob":
                relative = path.removeprefix("/apps/riob/")
                if (relative == "docs" or relative.startswith("docs/")) and "config" not in recursos:
                    return jsonify({"erro": "recurso nao liberado para este usuario"}), 403
                if relative.startswith("api/"):
                    api_path = relative.removeprefix("api/")
                    resource = api_path.split("/", 1)[0]
                    # Somente identificacao e Agent (filtrado internamente) sao comuns.
                    common = resource == "agent" or (resource == "me" and request.method == "GET")
                    aliases = {"custo-diario": "custo_diario", "custo-produto": "custo_produto", "dashboard_estoque": "estoque", "dashboard_vendas": "vendas",
                               "dashboard_processos": "processos", "processos-internos": "processos",
                               "dashboard_compras": "compras", "nfe": "config",
                               "dashboard_frota": "frota", "frota_resumo": "frota",
                               "frota_relatorio": "frota", "frota_historico": "frota",
                               "abastecimentos": "frota", "manutencoes": "frota",
                               "lavagens": "frota", "trocas_oleo": "frota", "trocas_pneu": "frota",
                               "status": "config", "backup": "config", "logs_exclusoes": "config",
                               "app": "config", "monitor_boot": "config", "sip": "config"}
                    required = aliases.get(resource, resource)
                    if api_path in {"custo-produto/dashboard", "custo-diario/dashboard"}:
                        required = "custo_produto_dashboard"
                    if api_path == "vendas/pdvs-totais" or api_path.startswith("vendas/pdvs-totais/"):
                        required = "vendas_pdvs"
                    if api_path == "vendas/orcamentos/relatorio":
                        required = "vendas_orcamentos_relatorio"
                    if api_path.startswith("estoque/contagens/"):
                        required = "estoque_contagem_relatorio" if api_path.startswith("estoque/contagens/relatorio") else "estoque_contagem_finalizar"
                    if api_path == "estoque/perdas" or api_path.startswith("estoque/perdas/"):
                        required = "estoque_perdas"
                    if api_path == "estoque/aprovacoes-pdf" or api_path.startswith("estoque/aprovacoes-pdf/"):
                        required = "estoque_documentos_aprovar"
                    if ("/config" in api_path or api_path.startswith("vendas/cache") or api_path.startswith("vendas/sellout")) and request.method not in {"GET", "HEAD"}:
                        required = "config"
                    read_dependencies = {
                        "estoque/produtos": {"estoque_contagem", "estoque_contagem_finalizar"},
                        "estoque/posicao": {"estoque_contagem", "estoque_contagem_finalizar"},
                        "veiculos": {"frota", "fretes", "escala", "cargas"},
                        "colaboradores": {"frota", "fretes", "escala", "cargas", "comissao"},
                    }
                    dependency = request.method in {"GET", "HEAD"} and bool(recursos & read_dependencies.get(api_path, set()))
                    if api_path == "estoque/importacoes-xml" or api_path.startswith("estoque/importacoes-xml/"):
                        dependency = dependency or "estoque_documentos_aprovar" in recursos
                    if request.method in {"GET", "HEAD"} and re.fullmatch(r"vendas/orcamentos/\d+/pdf", api_path):
                        dependency = dependency or "vendas_orcamentos_relatorio" in recursos
                    if not common and not dependency and required not in recursos:
                        return jsonify({"erro": "recurso nao liberado para este usuario"}), 403
                elif relative.startswith(("monitor/", "gestor-emails", "importar-xml")):
                    required = relative.split("/")[1] if relative.startswith("monitor/") else relative.split("/")[0]
                    if required not in recursos:
                        return jsonify({"erro": "recurso nao liberado para este usuario"}), 403

    return None


def visible_apps_for_user(usuario):
    apps = list_apps()
    if user_is_admin(usuario):
        return apps
    return [
        app_item
        for app_item in apps
        if app_visible_to_user(app_item, usuario)
    ]


def deployment_uses_portal():
    return RENDER_RUNTIME or configured_client_id() in {"", "nanotech", "cloud"}


def permission_catalog():
    """O mesmo manifest alimenta os menus e o cadastro de acessos."""
    catalog = []
    for item in [*list_apps(), system_manifest()]:
        resources = {"*": "Todas as funcoes"}
        for resource in item.get("access_resources") or []:
            resources[resource["recurso"]] = resource["nome"]
        # Preserva recursos ja concedidos mesmo quando o perfil move/omite atalhos.
        for definition in (item, app_menu_definition(item)):
            for groups_key in ("menu_groups", "config_groups"):
                for entries in (definition.get(groups_key) or {}).values():
                    for entry in entries:
                        resource = entry.get("recurso") or entry.get("permission")
                        if resource:
                            resources.setdefault(resource, entry.get("recurso_nome") or resource.replace("_", " ").replace("-", " ").capitalize())
        catalog.append({"app_key": item["app_key"], "nome": item["nome"],
                        "menus": menu_access.entries(item, configured_client_id()),
                        "recursos": [{"key": k, "nome": v} for k, v in resources.items()]})
    return catalog


def system_manifest():
    """Recursos do shell, independentes dos aplicativos contratados."""
    return read_json_file(BASE_DIR / "portal.app.json", {})


def validate_user_permissions(raw):
    if not isinstance(raw, dict):
        raise ValueError("Informe os acessos por modulo.")
    catalog = {a["app_key"]: {r["key"] for r in a["recursos"]} for a in permission_catalog()}
    result = {}
    for key, resources in raw.items():
        if key not in catalog or not isinstance(resources, list):
            raise ValueError("Modulo de acesso invalido.")
        if any(not isinstance(r, str) or r not in catalog[key] for r in resources):
            raise ValueError("Funcao de acesso invalida.")
        result[key] = sorted(set(resources))
    return result


def validate_menu_permissions(raw):
    if not isinstance(raw, dict):
        raise ValueError('Informe os itens de menu por modulo.')
    catalog = {item['app_key']: {entry['key'] for entry in item.get('menus', [])}
               for item in permission_catalog()}
    result = {}
    for key, choices in raw.items():
        if key not in catalog or not isinstance(choices, dict):
            raise ValueError('Modulo de menu invalido.')
        if any(resource not in catalog[key] or type(value) is not bool for resource, value in choices.items()):
            raise ValueError('Item de menu invalido.')
        result[key] = choices
    return result


def application_entry_url(usuario):
    apps = visible_apps_for_user(usuario)
    preferred = {"rio-branco": "riob", "senhor": "nanostore", "laboratorio": "pacs"}.get(configured_client_id())
    apps.sort(key=lambda item: item["app_key"] != preferred)
    for item in apps:
        if user_is_admin(usuario) or ("*" in allowed_resources_for_app(usuario, item["app_key"])
                                    and not menu_access.has_overrides(get_user_permissions(usuario).get(item['app_key'], set()))):
            return item["url"]
        for definition in (app_menu_definition(item), item):
            for groups_key in ("menu_groups", "config_groups"):
                for entries in (definition.get(groups_key) or {}).values():
                    for entry in menu_navigation_entries(entries, item, usuario):
                        if menu_item_visible(entry, item, usuario):
                            return entry["url"]
    return None


def menu_item_visible(item, app_item, usuario):
    # Abas internas permanecem no catalogo de acessos, sem duplicar o menu.
    if item.get('navigation_parent'):
        return False
    if user_is_admin(usuario):
        return True
    grants = get_user_permissions(usuario).get(app_item['app_key'], set())
    return menu_access.permitted({**item, 'recurso': item.get('recurso') or item.get('permission')}, grants)


def app_menu_definition(app_item):
    """O perfil do cliente reorganiza atalhos sem alterar o manifest global."""
    return (app_item.get("menu_profiles") or {}).get(configured_client_id(), app_item)


def menu_navigation_entries(items, app_item, usuario):
    """Um atalho por grupo de abas, apontando para uma aba ja autorizada."""
    for item in items:
        if item.get('navigation_parent'):
            continue
        if menu_item_visible(item, app_item, usuario):
            yield item
            continue
        # Quem possui somente uma aba continua chegando a ela pelo menu unico.
        # Mudar o destino do atalho nao concede acesso ao pai nem as outras abas.
        for child in items:
            if child.get('navigation_parent') != item['url']:
                continue
            candidate = {key: value for key, value in child.items() if key != 'navigation_parent'}
            if menu_item_visible(candidate, app_item, usuario):
                yield {**candidate, 'nome': item['nome']}
                break


def menu_sections(apps, usuario=None):
    """Agrupa atalhos dos manifests nos menus principais da plataforma."""
    sections = {section: [] for section in MENU_SECTIONS}
    sections["config"] = []
    for app_item in apps:
        if not app_visible_to_user(app_item, usuario):
            continue
        definition = app_menu_definition(app_item)
        groups = definition.get("menu_groups") or {}
        config_groups = definition.get("config_groups") or {}
        for section in MENU_SECTIONS:
            for item in menu_navigation_entries(groups.get(section, []), app_item, usuario):
                if menu_item_visible(item, app_item, usuario):
                    sections[section].append(
                        {
                            **item,
                            "nome": menu_display_name(item, app_item["nome"], section),
                            "app": app_item["nome"],
                            "app_key": app_item["app_key"],
                            "grupo": item.get("grupo") or "",
                        }
                    )
        for group_items in config_groups.values():
            for item in group_items:
                if menu_item_visible(item, app_item, usuario):
                    sections["config"].append(
                        {
                            **item,
                            "nome": menu_display_name(item, app_item["nome"], "config"),
                            "app": app_item["nome"],
                            "app_key": app_item["app_key"],
                            "grupo": item.get("grupo") or "",
                        }
                    )
    # Mantem as secoes de compatibilidade para telas existentes, mas o menu
    # principal agrupa operacoes e cadastros pelo aplicativo de origem.
    sections["modules"] = []
    shared = {"dashboards", "config", "relatorios", "import_export"}
    labels = {"cadastros": "Cadastros", "workflow": "Operacoes", "vendas": "Vendas",
              "compras": "Compras", "estoque": "Estoque", "financeiro": "Financeiro",
              "ponto": "Ponto", "automacao": "Automacao", "monitor": "Monitoramento",
              "docs": "Documentos"}
    for app_item in apps:
        if not app_visible_to_user(app_item, usuario):
            continue
        entries, seen = [], set()
        for section, items in (app_item.get("menu_groups") or {}).items():
            if section in shared:
                continue
            for item in items:
                if item.get("url") in seen or not menu_item_visible(item, app_item, usuario):
                    continue
                seen.add(item.get("url"))
                entries.append({**item, "nome": menu_display_name(item, app_item["nome"], section),
                                "grupo": labels.get(section, section)})
        if not entries and (user_is_admin(usuario) or ("*" in allowed_resources_for_app(usuario, app_item["app_key"])
                and not menu_access.has_overrides(get_user_permissions(usuario).get(app_item['app_key'], set())))):
            entries.append({"nome": "Abrir " + app_item["nome"], "url": app_item["url"], "grupo": ""})
        if entries:
            sections["modules"].append({"key": app_item["app_key"], "nome": app_item["nome"], "entries": entries})
    if configured_client_id() == "rio-branco" and any("rio-branco" in (item.get("menu_profiles") or {}) for item in apps):
        order = [("dashboards", "DASHBOARD"), ("workflow", "WORKFLOW"), ("gestao", "GESTAO"),
                 ("cadastros", "CADASTRO"), ("relatorios", "RELATORIOS"), ("import_export", "DADOS"),
                 ("estoque", "ESTOQUE"), ("monitor", "MONITOR"), ("config", "CONFIGURAR"),
                 ("docs", "DOCUMENTOS")]
        modules = ["riob", "financeiro", "sped", "riob-email", "riob-xml", "automacao", "chamados", "tecnologia", "impressoras", "zap"]
        sections["primary"] = []
        for key, label in order:
            grouped = []
            for module_key in modules:
                entries = [entry for entry in sections[key] if entry.get("app_key") == module_key]
                if entries:
                    grouped.append({"nome": entries[0]["app"], "entries": entries})
            if grouped or key == "config":
                sections["primary"].append({"key": key, "nome": label, "groups": grouped})
    return sections


def workflow_board_for_app(app_key, usuario):
    apps = list_apps()
    app_item = next((item for item in apps if item["app_key"] == app_key), None)
    if not app_item or not app_visible_to_user(app_item, usuario):
        return None
    cards = []
    for item in app_item.get("workflow_cards") or []:
        if menu_item_visible(item, app_item, usuario):
            cards.append({**item, "app": app_item["nome"]})
    if not cards:
        for item in (app_item.get("menu_groups") or {}).get("workflow", []):
            if menu_item_visible(item, app_item, usuario):
                cards.append({**item, "app": app_item["nome"]})
    return {
        "app": app_item,
        "cards": cards,
    }


# ---------------------------------------------------------------------------
# Autenticacao e contexto de telas
# ---------------------------------------------------------------------------
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("usuario_id"):
            if request.path.startswith("/api/"):
                return jsonify({"erro": "login necessario"}), 401
            return redirect(url_for("login_page"))
        return view(*args, **kwargs)

    return wrapped


def current_user_or_logout():
    user_id = session.get("usuario_id")
    if not user_id:
        return None
    user = get_user_by_id(user_id)
    if not user or int(user.get("ativo") or 0) != 1:
        session.clear()
        return None
    return public_user(user)


def portal_context(usuario=None):
    usuario = usuario or current_user_or_logout()
    apps = list_apps()
    visible_apps = visible_apps_for_user(usuario)
    client_config = client_contracts_payload()
    return {
        "usuario": usuario,
        "show_portal": deployment_uses_portal() and menu_navigation_access(usuario, '/') is not False,
        "apps": visible_apps,
        "menu": menu_sections(apps, usuario),
        "system_config": [entry for entry in system_manifest()["config_groups"]["sistema"]
                          if menu_item_visible(entry, {'app_key':'sistema'}, usuario)],
        "menu_access_state": menu_access_state(usuario, apps),
        "can_manage_logo": can_access(usuario, "sistema", "logo"),
        "config": get_config(),
        "themes": THEMES,
        "client_config": client_config,
        "active_client": client_config["activeClient"],
        "deploy_name": ((client_config["activeClient"] or {}).get("nome")
                        if configured_client_id() else "NanotechSoft") or "NanotechSoft",
        "deployment": {
            "mode": DEPLOY_MODE,
            "readOnly": CLOUD_READ_ONLY,
            "cacheProvider": CACHE_PROVIDER,
            "cacheClients": sorted(CACHE_DATABASE_MAP),
            "selectedCacheClient": selected_cache_client_id(),
        },
    }


@app.route("/login")
def login_page():
    if session.get("usuario_id"):
        return redirect(url_for("portal"))
    return render_template("login.html", config=get_config(), themes=THEMES)


@app.route("/")
@login_required
def portal():
    usuario = current_user_or_logout()
    if not usuario:
        return redirect(url_for("login_page"))
    if not deployment_uses_portal():
        target = application_entry_url(usuario)
        if target:
            return redirect(target)
        return render_template("access_pending.html", **portal_context(usuario))
    return render_template(
        "portal.html",
        **portal_context(usuario),
    )


@app.route("/cloud/client/<client_id>")
@login_required
def select_cloud_client(client_id):
    if not CLOUD_READ_ONLY:
        return jsonify({"erro": "selecao de cache disponivel somente no portal em nuvem"}), 404
    safe_id = slugify(client_id)
    if safe_id not in CACHE_DATABASE_MAP:
        return jsonify({"erro": "cache de cliente nao configurado"}), 404
    session["cache_client_id"] = safe_id
    return redirect(url_for("portal"))


@app.route("/config")
@login_required
def config_page():
    usuario = current_user_or_logout()
    if not usuario:
        return redirect(url_for("login_page"))
    return render_template(
        "config.html",
        **portal_context(usuario),
    )


@app.route("/api/config/logo", methods=["POST", "DELETE"])
@login_required
def api_config_logo():
    usuario = current_user_or_logout()
    if not usuario:
        return jsonify({"erro": "login necessario"}), 401
    if not can_access(usuario, "sistema", "logo"):
        return jsonify({"erro": "sem acesso para configurar a logo"}), 403
    current = get_config()
    logo_data = current.get("logo_data") or ""
    logo_url = current.get("logo_url") or ""
    if request.method == "DELETE":
        logo_data = ""
    elif "logo_url" in request.form:
        logo_url = request.form["logo_url"].strip()
        try:
            parsed = urllib.parse.urlsplit(logo_url)
            if logo_url and (len(logo_url) > 2048 or parsed.scheme not in {"http", "https"}
                             or not parsed.hostname or parsed.username or parsed.password
                             or re.search(r"[\s\\\x00-\x1f\x7f]", logo_url)):
                raise ValueError("URL invalida")
            parsed.port
        except ValueError:
            return jsonify({"erro": "Informe uma URL valida iniciada por https:// ou http://."}), 400
    if request.method == "POST":
        upload = request.files.get("logo")
        if not upload and "logo_url" not in request.form:
            return jsonify({"erro": "Selecione uma imagem ou informe o destino do clique."}), 400
    else:
        upload = None
    if upload:
        raw = upload.stream.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            return jsonify({"erro": "A imagem deve ter no maximo 2 MB."}), 400
        try:
            with Image.open(BytesIO(raw)) as source:
                if source.format not in {"PNG", "JPEG", "WEBP"} or source.width * source.height > 16_000_000:
                    raise ValueError("imagem invalida")
                source.thumbnail((640, 240))
                output = BytesIO()
                source.convert("RGBA").save(output, format="PNG")
            logo_data = "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            return jsonify({"erro": "Use uma imagem PNG, JPEG ou WebP valida, de ate 16 megapixels."}), 400
    conn = get_auth_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO portal_config (id, logo_data, logo_url) VALUES (1, %s, %s) "
            "ON DUPLICATE KEY UPDATE logo_data=VALUES(logo_data), logo_url=VALUES(logo_url)",
            (logo_data, logo_url),
        )
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return jsonify({"ok": True, "logo_data": logo_data, "logo_url": logo_url})


def quoted_identifier(name):
    name = str(name or "")
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise ValueError(f"identificador invalido: {name}")
    return f"`{name}`"


def json_safe_value(value):
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return {"__bytes_b64": base64.b64encode(value).decode("ascii")}
    return value


def restore_value(value):
    if isinstance(value, dict) and set(value.keys()) == {"__bytes_b64"}:
        return base64.b64decode(value["__bytes_b64"])
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def current_database_tables(cur):
    cur.execute(
        """
        SELECT TABLE_NAME
        FROM information_schema.TABLES
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_TYPE = 'BASE TABLE'
        ORDER BY TABLE_NAME
        """
    )
    return [row["TABLE_NAME"] if isinstance(row, dict) else row[0] for row in cur.fetchall()]


def table_columns(cur, table):
    cur.execute(
        """
        SELECT COLUMN_NAME
        FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
        ORDER BY ORDINAL_POSITION
        """,
        (table,),
    )
    return [row["COLUMN_NAME"] if isinstance(row, dict) else row[0] for row in cur.fetchall()]


def export_portal_backup():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    tables = current_database_tables(cur)
    backup_tables = {}
    counts = {}
    for table in tables:
        cur.execute(f"SELECT * FROM {quoted_identifier(table)}")
        rows = []
        for row in cur.fetchall():
            rows.append({key: json_safe_value(value) for key, value in row.items()})
        backup_tables[table] = rows
        counts[table] = len(rows)
    cur.close()
    conn.close()
    return {
        "format": BACKUP_FORMAT,
        "version": BACKUP_VERSION,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "database": DB_CONFIG["database"],
        "tables": backup_tables,
        "counts": counts,
    }


def restore_portal_backup(payload):
    if not isinstance(payload, dict):
        raise ValueError("backup invalido")
    if payload.get("format") != BACKUP_FORMAT:
        raise ValueError("arquivo nao e um backup do portal NanotechSoft")
    if int(payload.get("version") or 0) != BACKUP_VERSION:
        raise ValueError("versao de backup nao suportada")
    backup_tables = payload.get("tables")
    if not isinstance(backup_tables, dict):
        raise ValueError("backup sem tabelas")

    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    restored = {}
    try:
        current_tables = current_database_tables(cur)
        target_tables = [table for table in current_tables if table in backup_tables]
        if not target_tables:
            raise ValueError("backup nao contem tabelas compativeis com o banco atual")

        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for table in reversed(target_tables):
            cur.execute(f"DELETE FROM {quoted_identifier(table)}")

        for table in target_tables:
            rows = backup_tables.get(table)
            if not isinstance(rows, list):
                raise ValueError(f"tabela {table} invalida no backup")
            columns = table_columns(cur, table)
            count = 0
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError(f"linha invalida na tabela {table}")
                values = {column: restore_value(row[column]) for column in columns if column in row}
                if not values:
                    continue
                cols_sql = ", ".join(quoted_identifier(column) for column in values)
                placeholders = ", ".join(["%s"] * len(values))
                cur.execute(
                    f"INSERT INTO {quoted_identifier(table)} ({cols_sql}) VALUES ({placeholders})",
                    tuple(values.values()),
                )
                count += 1
            restored[table] = count

        cur.execute("SET FOREIGN_KEY_CHECKS=1")
        conn.commit()
    except Exception:
        conn.rollback()
        try:
            cur.execute("SET FOREIGN_KEY_CHECKS=1")
        except Exception:
            pass
        raise
    finally:
        cur.close()
        conn.close()
    return restored


def current_admin_or_json_error():
    usuario = current_user_or_logout()
    if not usuario:
        return None, (jsonify({"erro": "login necessario"}), 401)
    if not user_is_admin(usuario):
        return None, (jsonify({"erro": "somente administradores podem usar esta area"}), 403)
    return usuario, None


NANOSTORE_USER_PROFILES = {
    "pharmacy": "Farmacia",
    "store": "Loja",
    "distributor": "Distribuidora",
    "commerce": "Comercio",
    "food": "Alimentos",
    "services": "Prestador de servicos",
}


def portal_users_payload():
    conn = get_auth_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT id, nome, login, perfil, nanostore_perfil, ativo
        FROM usuarios
        ORDER BY nome, login
        """
    )
    users = []
    for row in cur.fetchall():
        item = public_user(row)
        item["ativo"] = bool(row.get("ativo"))
        users.append(item)
    cur.execute("SELECT usuario_id, app_key, recurso, permitido FROM usuario_app_permissoes WHERE permitido=1 OR recurso LIKE 'menu:%'")
    by_id = {u["id"]: u for u in users}
    for u in users:
        u["permissoes"] = {}
        u['permissoes_menu'] = {}
    for row in cur.fetchall():
        if row["usuario_id"] in by_id:
            if row['recurso'].startswith('menu:'):
                by_id[row['usuario_id']]['permissoes_menu'].setdefault(row['app_key'], {})[row['recurso']] = bool(row.get('permitido', 1))
            else:
                by_id[row["usuario_id"]]["permissoes"].setdefault(row["app_key"], []).append(row["recurso"])
    cur.close()
    conn.close()
    return {
        "ok": True,
        "catalogo_acessos": permission_catalog(),
        "usuarios": users,
        "nanostore_perfis": [
            {"key": key, "name": name}
            for key, name in NANOSTORE_USER_PROFILES.items()
        ],
    }


@app.route("/api/usuarios")
@login_required
def api_users():
    _, error = current_admin_or_json_error()
    if error:
        return error
    return jsonify(portal_users_payload())


@app.route("/api/usuarios", defaults={"user_id": None}, methods=["POST"])
@app.route("/api/usuarios/<int:user_id>", methods=["PUT"])
@login_required
def api_update_user(user_id):
    admin, error = current_admin_or_json_error()
    if error:
        return error

    payload = request.get_json(silent=True) or {}
    nome = str(payload.get("nome") or "").strip()
    login = str(payload.get("login") or "").strip().lower()
    perfil = str(payload.get("perfil") or "usuario").strip().lower()
    nanostore_perfil = str(payload.get("nanostore_perfil") or "").strip().lower()
    senha = str(payload.get("senha") or "")
    ativo = as_bool(payload.get("ativo"), True)

    if not nome:
        return jsonify({"erro": "informe o nome do usuario"}), 400
    if not re.fullmatch(r"[a-z0-9._-]{3,80}", login):
        return jsonify({"erro": "login deve ter de 3 a 80 letras, numeros, ponto, hifen ou sublinhado"}), 400
    if perfil not in {"admin", "usuario"}:
        return jsonify({"erro": "perfil de acesso invalido"}), 400
    if nanostore_perfil and nanostore_perfil not in NANOSTORE_USER_PROFILES:
        return jsonify({"erro": "perfil do NanoStore invalido"}), 400
    if senha and len(senha) < 4:
        return jsonify({"erro": "a nova senha deve ter ao menos 4 caracteres"}), 400
    if int(admin["id"]) == user_id and (perfil != "admin" or not ativo):
        return jsonify({"erro": "o administrador conectado nao pode remover o proprio acesso"}), 400

    try:
        permissions = validate_user_permissions(payload["permissoes"]) if "permissoes" in payload else None
        menu_permissions = validate_menu_permissions(payload['permissoes_menu']) if 'permissoes_menu' in payload else None
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400
    if user_id is None and not senha:
        return jsonify({"erro": "informe a senha do novo usuario"}), 400
    conn = get_auth_conn()
    cur = conn.cursor(dictionary=True)
    try:
        if user_id is not None:
            cur.execute("SELECT id FROM usuarios WHERE id=%s LIMIT 1", (user_id,))
            if not cur.fetchone():
                return jsonify({"erro": "usuario nao encontrado"}), 404
        cur.execute("SELECT id FROM usuarios WHERE login=%s AND id<>%s LIMIT 1", (login, user_id or 0))
        if cur.fetchone():
            return jsonify({"erro": "este login ja esta em uso"}), 409

        fields = ["nome=%s", "login=%s", "perfil=%s", "nanostore_perfil=%s", "ativo=%s"]
        values = [nome, login, perfil, nanostore_perfil, int(ativo)]
        if senha:
            fields.append("senha=%s")
            values.append(generate_password_hash(senha))
        values.append(user_id)
        if user_id is None:
            cur.execute("INSERT INTO usuarios (nome,login,senha,perfil,nanostore_perfil,ativo) VALUES (%s,%s,%s,%s,%s,%s)",
                        (nome, login, generate_password_hash(senha), perfil, nanostore_perfil, int(ativo)))
            user_id = cur.lastrowid
            values[-1] = user_id
        cur.execute(f"UPDATE usuarios SET {', '.join(fields)} WHERE id=%s", tuple(values))

        if permissions is not None:
            # Somente os modulos deste deploy; nunca apagar acessos fora do catalogo.
            for module in permission_catalog():
                key = module["app_key"]
                cur.execute("DELETE FROM usuario_app_permissoes WHERE usuario_id=%s AND app_key=%s AND recurso NOT LIKE 'menu:%%'", (user_id, key))
                for resource in permissions.get(key, []):
                    cur.execute("INSERT INTO usuario_app_permissoes (usuario_id,app_key,recurso,permitido) VALUES (%s,%s,%s,1)",
                                (user_id, key, resource))
        if menu_permissions is not None:
            for key, choices in menu_permissions.items():
                for resource, permitted in choices.items():
                    cur.execute('DELETE FROM usuario_app_permissoes WHERE usuario_id=%s AND app_key=%s AND recurso=%s', (user_id, key, resource))
                    cur.execute('INSERT INTO usuario_app_permissoes (usuario_id,app_key,recurso,permitido) VALUES (%s,%s,%s,%s)',
                                (user_id, key, resource, int(permitted)))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()
    return jsonify(portal_users_payload())


@app.route("/api/usuarios/<int:user_id>", methods=["DELETE"])
@login_required
def api_delete_user(user_id):
    admin, error = current_admin_or_json_error()
    if error:
        return error
    if int(admin["id"]) == user_id:
        return jsonify({"erro": "o administrador conectado nao pode excluir o proprio usuario"}), 400

    conn = get_auth_conn()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT id FROM usuarios WHERE id=%s LIMIT 1", (user_id,))
        if not cur.fetchone():
            return jsonify({"erro": "usuario nao encontrado"}), 404
        cur.execute("DELETE FROM usuarios WHERE id=%s", (user_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()
    return jsonify(portal_users_payload())


@app.route("/api/backup/export")
@login_required
def api_backup_export():
    _, error = current_admin_or_json_error()
    if error:
        return error
    backup = export_portal_backup()
    body = json.dumps(backup, ensure_ascii=False, indent=2)
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"nanotechsoft-backup_{timestamp}.json"
    return Response(
        body,
        mimetype="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/api/backup/import", methods=["POST"])
@login_required
def api_backup_import():
    _, error = current_admin_or_json_error()
    if error:
        return error
    try:
        if request.is_json:
            payload = request.get_json(silent=False)
        else:
            file = request.files.get("backup")
            if not file:
                return jsonify({"erro": "envie um arquivo de backup"}), 400
            raw = file.read(MAX_BACKUP_BYTES + 1)
            if len(raw) > MAX_BACKUP_BYTES:
                return jsonify({"erro": "arquivo de backup muito grande"}), 413
            payload = json.loads(raw.decode("utf-8-sig"))
        restored = restore_portal_backup(payload)
        return jsonify({"ok": True, "restored": restored})
    except json.JSONDecodeError:
        return jsonify({"erro": "JSON invalido"}), 400
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400


@app.route("/workflow/<app_key>")
@login_required
def workflow_kanban_page(app_key):
    usuario = current_user_or_logout()
    board = workflow_board_for_app(app_key, usuario)
    if not board:
        return jsonify({"erro": "workflow nao encontrado"}), 404
    return render_template(
        "workflow_kanban.html",
        active_page="workflow",
        board=board,
        **portal_context(usuario),
    )


def riob_app_path(app_key, subpath=""):
    default = RIOB_ROUTE_DEFAULTS.get(app_key, "/")
    if app_key in {"riob-xml", "riob-email"}:
        # Os servicos integrados conservam o prefixo do respectivo blueprint.
        return default + subpath.lstrip("/")
    if subpath:
        return "/" + subpath.lstrip("/")
    return default


def rewrite_riob_location(value, prefix="/apps/riob"):
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme and parsed.netloc:
        if value.startswith(RIOB_BASE_URL):
            path = parsed.path or "/"
            return prefix + path + (("?" + parsed.query) if parsed.query else "")
        return value
    if value.startswith(prefix):
        return value
    if value.startswith("/apps/"):
        return value
    if value.startswith("/"):
        return prefix + value
    return value


def rewrite_riob_html(content, prefix="/apps/riob"):
    text = content.decode("utf-8", errors="replace")
    replacements = {
        'href="/': f'href="{prefix}/',
        "href='/": f"href='{prefix}/",
        'src="/': f'src="{prefix}/',
        "src='/": f"src='{prefix}/",
        'action="/': f'action="{prefix}/',
        "action='/": f"action='{prefix}/",
        'fetch("/': f'fetch("{prefix}/',
        "fetch('/": f"fetch('{prefix}/",
        'window.open("/': f'window.open("{prefix}/',
        "window.open('/": f"window.open('{prefix}/",
        '"/api/': f'"{prefix}/api/',
        "'/api/": f"'{prefix}/api/",
        "`/api/": f"`{prefix}/api/",
        '"/monitor/': f'"{prefix}/monitor/',
        "'/monitor/": f"'{prefix}/monitor/",
        "`/monitor/": f"`{prefix}/monitor/",
        '"/importar-xml/': f'"{prefix}/importar-xml/',
        "'/importar-xml/": f"'{prefix}/importar-xml/",
        "`/importar-xml/": f"`{prefix}/importar-xml/",
        '"/gestor-emails/': f'"{prefix}/gestor-emails/',
        "'/gestor-emails/": f"'{prefix}/gestor-emails/",
        "`/gestor-emails/": f"`{prefix}/gestor-emails/",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)

    text = inject_before_body_close(text, riob_hash_bridge_script())
    return apply_standalone_theme(text).encode("utf-8")


def riob_hash_bridge_script():
    return """
<script>
(function() {
  function openFromHash() {
    var hash = (window.location.hash || "").replace(/^#/, "");
    if (!hash) return;
    var parts = hash.split(":");
    var section = parts[0] || "";
    var view = parts[1] || "";
    try {
      if (section === "comunicacao" && typeof window.toggleChatPopup === "function") {
        window.toggleChatPopup(true, ["chat", "ia", "telefonia"].includes(view) ? view : "chat");
        return;
      }
      if (section === "config" && view && typeof window.openConfigView === "function") {
        window.openConfigView(null, view);
        return;
      }
      if (section === "monitor" && view && typeof window.openMonitorView === "function") {
        window.openMonitorView(null, view);
        return;
      }
      if (section === "dashboard" && view && typeof window.openDashboardView === "function") {
        window.openDashboardView(null, view);
        return;
      }
      if (section === "cadastros" && view && typeof window.openCadastrosView === "function") {
        window.openCadastrosView(null, view);
        return;
      }
      if (section === "processos" && typeof window.openProcessosInternos === "function") {
        window.openProcessosInternos(null);
        return;
      }
      if (section === "compras" && typeof window.openComprasView === "function") {
        window.openComprasView(null, view || "previsao");
        return;
      }
      if (section === "comissao" && typeof window.openComissaoView === "function") {
        window.openComissaoView(null, view || "lancamento");
        return;
      }
      if (section === "comissao" && typeof window.openWorkflowView === "function") {
        window.openWorkflowView(null, "comissao");
        return;
      }
      if (section === "gestaofrota" && view && typeof window.openGestaoFrotaView === "function") {
        if (view === "cargas" && typeof window.openGestaoFrotaCargas === "function") {
          window.openGestaoFrotaCargas(null);
          return;
        }
        if (view === "escala" && typeof window.openGestaoFrotaEscala === "function") {
          window.openGestaoFrotaEscala(null);
          return;
        }
        window.openGestaoFrotaView(null, view);
        return;
      }
      if (section === "workflow" && view && typeof window.openWorkflowView === "function") {
        window.openWorkflowView(null, view);
        return;
      }
      if (section === "vendas" && view && typeof window.openVendasView === "function") {
        if (view === "comissao" && typeof window.openVendasComissao === "function") {
          window.openVendasComissao(null);
          return;
        }
        if (["importar", "vendas_diario_importar", "importar_vendas_diario"].includes(view) && typeof window.openWorkflowView === "function") {
          window.openWorkflowView(null, "vendas_diario_importar");
          return;
        }
        if (["diario", "vendas_diario", "kanban"].includes(view) && typeof window.openWorkflowView === "function") {
          window.openWorkflowView(null, "vendas_diario");
          return;
        }
        window.openVendasView(null, view);
        return;
      }
      if (section === "estoque" && typeof window.openEstoqueView === "function") {
        if (view === "importar_xml" && typeof window.openComprasView === "function") {
          window.openComprasView(null, "importar_xml_bipe");
          return;
        }
        if (["importar_xml_bipe", "importar_xml_auto"].includes(view) && typeof window.openComprasView === "function") {
          window.openComprasView(null, view);
          return;
        }
        window.openEstoqueView(null, view || "posicao");
        return;
      }
      if (section === "relatorios" && typeof window.openRelatoriosView === "function") {
        window.openRelatoriosView(null, view || "estoque_comprometido");
        return;
      }
      if (section && typeof window.showTab === "function") {
        window.showTab(section, document.querySelector('[data-tab="' + section + '"]'));
      }
    } catch (err) {
      console.warn("NanotechSoft RioB hash bridge:", err);
    }
  }
  window.addEventListener("load", function() { setTimeout(openFromHash, 250); });
  window.addEventListener("hashchange", openFromHash);
})();
</script>
"""


def rewrite_riob_javascript(content, prefix="/apps/riob"):
    text = content.decode("utf-8", errors="replace")
    replacements = {
        '"/api/': f'"{prefix}/api/',
        "'/api/": f"'{prefix}/api/",
        "`/api/": f"`{prefix}/api/",
        '"/monitor/': f'"{prefix}/monitor/',
        "'/monitor/": f"'{prefix}/monitor/",
        "`/monitor/": f"`{prefix}/monitor/",
        '"/importar-xml/': f'"{prefix}/importar-xml/',
        "'/importar-xml/": f"'{prefix}/importar-xml/",
        "`/importar-xml/": f"`{prefix}/importar-xml/",
        '"/gestor-emails/': f'"{prefix}/gestor-emails/',
        "'/gestor-emails/": f"'{prefix}/gestor-emails/",
        "`/gestor-emails/": f"`{prefix}/gestor-emails/",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    return text.encode("utf-8")


def open_riob_request(req, timeout=120):
    if RIOB_SSL_VERIFY:
        return urllib.request.urlopen(req, timeout=timeout)
    context = ssl._create_unverified_context()
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context),
        urllib.request.HTTPRedirectHandler(),
    )
    return opener.open(req, timeout=timeout)


@app.route("/healthz/riob")
def healthz_riob():
    if not RIOB_BASE_URL:
        return jsonify({
            "ok": False,
            "mode": "proxy_only",
            "error_type": "ConfigurationError",
            "message": "RIOB_BASE_URL externa nao configurada.",
        }), 503
    parsed = urllib.parse.urlparse(RIOB_BASE_URL)
    result = {
        "ok": False,
        "origin_host": _masked_host(parsed.hostname),
        "origin_port": parsed.port,
        "origin_scheme": parsed.scheme,
        "mode": "local" if parsed.hostname in {"127.0.0.1", "localhost", "::1"} else "proxy",
    }
    started = time.monotonic()
    try:
        req = urllib.request.Request(
            f"{RIOB_BASE_URL}/api/status",
            headers={"Accept": "application/json"},
        )
        with open_riob_request(req, timeout=15) as resp:
            result["upstream_status"] = resp.status
            result["ok"] = 200 <= resp.status < 300
    except urllib.error.HTTPError as exc:
        result["upstream_status"] = exc.code
        result["error_type"] = type(exc).__name__
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        result["error_type"] = type(exc).__name__
        result["network_error"] = type(reason).__name__ if reason is not None else "Unknown"
        errno = getattr(reason, "errno", None)
        if errno is not None:
            result["network_errno"] = errno
    except Exception as exc:
        result["error_type"] = type(exc).__name__
    result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return jsonify(result), (200 if result["ok"] else 503)


def local_riob_prefix(app_key):
    return f"/apps/{app_key}/riob"


def rewrite_local_riob_location(value, app_key):
    prefix = local_riob_prefix(app_key)
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme and parsed.netloc:
        return prefix + (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
    if value.startswith(prefix):
        return value
    if value.startswith("/apps/"):
        return value
    if value.startswith("/"):
        return prefix + value
    return value


def rewrite_local_riob_text(content, app_key, apply_theme=False):
    prefix = local_riob_prefix(app_key)
    text = content.decode("utf-8", errors="replace")
    replacements = {
        'href="/': f'href="{prefix}/',
        "href='/": f"href='{prefix}/",
        'src="/': f'src="{prefix}/',
        "src='/": f"src='{prefix}/",
        'action="/': f'action="{prefix}/',
        "action='/": f"action='{prefix}/",
        'fetch("/': f'fetch("{prefix}/',
        "fetch('/": f"fetch('{prefix}/",
        'window.open("/': f'window.open("{prefix}/',
        "window.open('/": f"window.open('{prefix}/",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    # Rotas absolutas de outros aplicativos do Portal nao recebem o prefixo
    # do app local atual (por exemplo, /apps/riob-email/riob/).
    text = text.replace(f"{prefix}/apps/", "/apps/")
    if apply_theme:
        if app_key == "riob":
            text = inject_before_body_close(text, riob_hash_bridge_script())
        text = apply_standalone_theme(text)
    return text.encode("utf-8")


def ensure_local_riob_app(app_key):
    cfg = LOCAL_RIOB_APPS.get(app_key)
    if not cfg:
        log_app_startup_error(app_key, "configuracao local do app nao encontrada")
        return False
    port = int(cfg["port"])
    if tcp_open("127.0.0.1", port):
        _app_startup_errors.pop(app_key, None)
        return True

    with _local_riob_lock:
        if tcp_open("127.0.0.1", port):
            _app_startup_errors.pop(app_key, None)
            return True
        proc = _local_riob_procs.get(app_key)
        if proc is not None and proc.poll() is None:
            time.sleep(0.5)
            ok = tcp_open("127.0.0.1", port)
            if ok:
                _app_startup_errors.pop(app_key, None)
            return ok

        cwd = Path(cfg["cwd"])
        script = cwd / str(cfg["script"])
        if not script.exists():
            log_app_startup_error(app_key, f"codigo nao encontrado em {script}")
            return False

        app_env = {key: str(value) for key, value in (cfg.get("env") or {}).items()}
        database_name = app_env.get("DB_NAME")
        if database_name:
            try:
                ensure_mysql_database(database_name)
            except Exception as exc:
                log_app_startup_error(app_key, f"falha ao preparar banco {database_name}: {exc}")
                return False

        python_bin = BASE_DIR / ".venv" / "bin" / "python"
        if not python_bin.exists():
            python_bin = Path(sys.executable)

        env = os.environ.copy()
        env.pop("WERKZEUG_SERVER_FD", None)
        env.pop("WERKZEUG_RUN_MAIN", None)
        env.update(app_env)
        env.setdefault("PYTHONUNBUFFERED", "1")

        try:
            log_path = BASE_DIR / f"{app_key}.log"
            log_file = log_path.open("ab")
            _local_riob_procs[app_key] = subprocess.Popen(
                [str(python_bin), str(script.name)],
                cwd=str(cwd),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        except Exception as exc:
            log_app_startup_error(app_key, exc)
            return False
        startup_wait = float(cfg.get("startup_wait") or 15)
        attempts = max(1, int(startup_wait / 0.25))
        for _ in range(attempts):
            if tcp_open("127.0.0.1", port):
                _app_startup_errors.pop(app_key, None)
                return True
            time.sleep(0.25)
        log_app_startup_error(app_key, f"processo iniciou, mas a porta 127.0.0.1:{port} nao respondeu")
    return False


def warmup_render_riob():
    """Inicia o RioB antes do primeiro acesso quando ele compartilha o container."""
    render_runtime = str(os.environ.get("RENDER") or "").strip().lower() == "true"
    riob_target = urllib.parse.urlparse(RIOB_BASE_URL)
    if not render_runtime or riob_target.hostname not in {"127.0.0.1", "localhost", "::1"}:
        return
    threading.Thread(
        target=ensure_local_riob_app,
        args=("riob",),
        name="riob-render-warmup",
        daemon=True,
    ).start()


def local_riob_proxy_response(app_key, subpath=""):
    usuario = current_user_or_logout()
    if not usuario:
        return redirect(url_for("login_page"))
    if not app_visible_to_user({"app_key": app_key}, usuario):
        return jsonify({"erro": "app nao liberado para este usuario"}), 403
    if not ensure_local_riob_app(app_key):
        return render_template(
            "app_placeholder.html",
            app_key=app_key,
            mensagem=app_startup_message(app_key, f"Nao foi possivel iniciar o modulo local {app_key}."),
            **portal_context(usuario),
        ), 502

    port = LOCAL_RIOB_APPS[app_key]["port"]
    upstream_path = "/" + (subpath or "").lstrip("/")
    query = request.query_string.decode("utf-8", errors="ignore")
    upstream_url = f"http://127.0.0.1:{port}{upstream_path}"
    if query:
        upstream_url += "?" + query

    headers = {}
    for key, value in request.headers.items():
        if key.lower() in {"host", "connection", "content-length", "accept-encoding"}:
            continue
        headers[key] = value
    headers.update(user_identity_headers_for_app(usuario, app_key))
    headers["X-Forwarded-Prefix"] = f"/apps/{app_key}"
    data = request.get_data() if request.method in {"POST", "PUT", "PATCH"} else None
    req = urllib.request.Request(upstream_url, data=data, headers=headers, method=request.method)

    # O redirecionamento precisa voltar ao navegador para que uma rota de outro
    # modulo (por exemplo, XML -> Gestor de E-mails) seja processada novamente
    # pelo Portal. O urlopen padrao segue o Location dentro do processo atual e
    # transforma /apps/riob-email/... em uma requisicao indevida ao app XML.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, redirect_req, fp, code, msg, redirect_headers, newurl):
            return None

    opener = urllib.request.build_opener(NoRedirect)

    try:
        with opener.open(req, timeout=120) as resp:
            body = resp.read()
            status = resp.status
            resp_headers = resp.headers
    except urllib.error.HTTPError as exc:
        body = exc.read()
        status = exc.code
        resp_headers = exc.headers
    except Exception as exc:
        return render_template(
            "app_placeholder.html",
            app_key=app_key,
            mensagem=f"Nao foi possivel acessar o modulo local {app_key}: {exc}",
            **portal_context(usuario),
        ), 502

    content_type = resp_headers.get("Content-Type") or mimetypes.guess_type(upstream_path)[0] or "application/octet-stream"
    if "text/html" in content_type:
        body = rewrite_local_riob_text(body, app_key, apply_theme=True)
    elif "javascript" in content_type or upstream_path.endswith((".js", ".css")):
        body = rewrite_local_riob_text(body, app_key)

    response = Response(body, status=status, content_type=content_type)
    excluded = {
        "connection",
        "content-encoding",
        "content-length",
        "transfer-encoding",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "upgrade",
    }
    for key, value in resp_headers.items():
        lk = key.lower()
        if lk in excluded:
            continue
        if lk == "location":
            value = rewrite_local_riob_location(value, app_key)
        response.headers[key] = value
    return response


def integrate_riob_module_page(body, usuario, documentation=False):
    """Mantem a tarefa XML/Email no shell, isolando os estilos do legado."""
    text = body.decode("utf-8", errors="replace")
    # Apenas as paginas dos blueprints: previews de mensagens, downloads e
    # respostas de API nao recebem shell. Aceita tambem backends anteriores.
    text, xml_page = re.subn(
        r'(<body[^>]*>\s*<div class="box">)\s*<nav>.*?</nav>\s*<hr>',
        r'\1', text, count=1, flags=re.I | re.S,
    )
    text, email_page = re.subn(
        r'(<body[^>]*>)\s*<header><h2>Gestao de e-mails e anexos</h2><nav>.*?</nav></header>',
        r'\1', text, count=1, flags=re.I | re.S,
    )
    if not (xml_page or email_page or documentation):
        return body
    # Formularios e links voltam pelo portal, sem empilhar shells no iframe.
    page_url = request.full_path if request.query_string else request.path
    base = '<base target="_top" href="' + html_lib.escape(page_url, quote=True) + '">'
    text = re.sub(r'(<head[^>]*>)', lambda match: match[0] + base, text, count=1, flags=re.I)
    # Um form sem action usa about:srcdoc, mesmo havendo <base>.
    text = re.sub(r'<form\b(?![^>]*\baction\s*=)([^>]*)>',
                  lambda match: '<form action="' + html_lib.escape(page_url, quote=True) + '"' + match[1] + '>',
                  text, flags=re.I)
    text = re.sub(r'(?<![\w.])location\.href\s*=', 'window.top.location.href=', text)
    if request.headers.get("Sec-Fetch-Dest") == "iframe":
        return text.encode("utf-8")
    frame = {"frame_url": page_url} if documentation else {"frame_document": text}
    return render_template(
        "integrated_frame.html", app_nome="Documentacao RioB" if documentation else "XML" if xml_page else "Email",
        **frame, **portal_context(usuario),
    ).encode("utf-8")


def riob_proxy_response(app_key="riob", subpath="", embedded=False):
    usuario = current_user_or_logout()
    if not usuario:
        return redirect(url_for("login_page"))
    if not app_visible_to_user({"app_key": app_key}, usuario):
        return jsonify({"erro": "app nao liberado para este usuario"}), 403
    if not RIOB_BASE_URL:
        return render_template(
            "app_placeholder.html",
            app_key=app_key,
            mensagem="Portal em modo proxy: configure uma origem HTTPS externa em RIOB_BASE_URL.",
            **portal_context(usuario),
        ), 503

    # Com uma origem externa configurada, o Portal atua como proxy reverso e
    # mantem a URL publica do Render no navegador. O subprocesso local existe
    # apenas como compatibilidade quando a origem aponta para loopback.
    riob_target = urllib.parse.urlparse(RIOB_BASE_URL)
    if riob_target.hostname in {"127.0.0.1", "localhost", "::1"}:
        if not ensure_local_riob_app("riob"):
            return render_template(
                "app_placeholder.html",
                app_key=app_key,
                mensagem=app_startup_message("riob", "Nao foi possivel iniciar o RioB local."),
                **portal_context(usuario),
            ), 502

    route = "/" if embedded else riob_app_path(app_key, subpath)
    parsed_default = urllib.parse.urlparse(route)
    upstream_path = parsed_default.path or "/"
    upstream_query = parsed_default.query
    query = request.query_string.decode("utf-8", errors="ignore")
    if query:
        upstream_query = f"{upstream_query}&{query}" if upstream_query else query

    upstream_url = f"{RIOB_BASE_URL}{upstream_path}"
    if upstream_query:
        upstream_url += "?" + upstream_query

    headers = {}
    for key, value in request.headers.items():
        lk = key.lower()
        if lk in {"host", "connection", "content-length", "accept-encoding"}:
            continue
        headers[key] = value
    headers.update(user_identity_headers_for_app(usuario, "riob"))
    headers["X-Forwarded-Prefix"] = "/apps/riob"

    data = request.get_data() if request.method in {"POST", "PUT", "PATCH"} else None
    req = urllib.request.Request(upstream_url, data=data, headers=headers, method=request.method)

    try:
        with open_riob_request(req, timeout=120) as resp:
            body = resp.read()
            status = resp.status
            resp_headers = resp.headers
    except urllib.error.HTTPError as exc:
        body = exc.read()
        status = exc.code
        resp_headers = exc.headers
    except Exception as exc:
        return render_template(
            "app_placeholder.html",
            app_key=app_key,
            mensagem=f"Nao foi possivel acessar o RioB em {RIOB_BASE_URL}: {exc}",
            **portal_context(usuario),
        ), 502

    content_type = resp_headers.get("Content-Type", "application/octet-stream")
    if "text/html" in content_type:
        body = rewrite_riob_html(body)
        if app_key in {"riob-xml", "riob-email"}:
            for module in ("riob-xml", "riob-email"):
                body = body.replace(("/apps/riob" + RIOB_ROUTE_DEFAULTS[module]).encode(), ("/apps/" + module + "/riob/").encode())
        if embedded:
            embedded_style = """
<style id="nanotech-riob-embedded">
  .topo,
  .menu,
  .menu-overlay,
  .nanotech-badge,
  #menuLogoutBtn {
    display: none !important;
  }
  html,
  body {
    min-height: 100% !important;
    margin: 0 !important;
    padding: 0 !important;
  }
  html {
    overflow-x: hidden !important;
    overflow-y: scroll !important;
    scrollbar-gutter: stable;
  }
  body:not(.modal-open):not(.login-active):not(.menu-open) {
    overflow-y: auto !important;
  }
  body {
    padding-top: 12px !important;
  }
  .kanban {
    overflow-x: scroll !important;
    overflow-y: visible !important;
    padding-bottom: 16px !important;
  }
</style>
"""
            text = body.decode("utf-8", errors="replace")
            text = text.replace("</head>", embedded_style + "</head>", 1)
            if not user_is_admin(usuario):
                state = json.dumps(menu_access_state(usuario, [menu_manifest('riob')])).replace('<', '\\u003c')
                guard = ('<script type="application/json" id="menuAccessState">' + state + '</script>'
                         '<script src="' + url_for('static', filename='menu-access.js') + '"></script>'
                         '<style>.menu-access-blocked body > :not(#menuAccessDenied){display:none!important}</style>')
                text = re.sub(r'(<body\b[^>]*>)', lambda match: match.group(1) + guard, text, count=1)
            body = text.encode("utf-8")
        else:
            body = integrate_riob_module_page(body, usuario, documentation=upstream_path.startswith("/docs/"))
    elif "javascript" in content_type or upstream_path.endswith(".js"):
        body = rewrite_riob_javascript(body)

    response = Response(body, status=status, content_type=content_type)
    excluded = {
        "connection",
        "content-encoding",
        "content-length",
        "transfer-encoding",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "upgrade",
    }
    for key, value in resp_headers.items():
        lk = key.lower()
        if lk in excluded:
            continue
        if lk == "location":
            value = rewrite_riob_location(value)
            if app_key in {"riob-xml", "riob-email"}:
                for module in ("riob-xml", "riob-email"):
                    prefix = "/apps/riob" + RIOB_ROUTE_DEFAULTS[module]
                    if value.startswith(prefix):
                        value = value.replace(prefix, "/apps/" + module + "/riob/", 1)
        response.headers[key] = value
    return response


@app.route("/apps/riob", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@app.route("/apps/riob/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@app.route("/apps/riob/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@login_required
def riob_proxy(subpath=""):
    if request.method == "GET" and not subpath:
        usuario = current_user_or_logout()
        frame_url = url_for("riob_proxy", subpath="embed")
        active_page = "dashboards"
        if (
            usuario
            and not user_is_admin(usuario)
            and get_user_permissions(usuario).get("riob", set()) == {"vendas"}
        ):
            frame_url += "#vendas:orcamento"
            active_page = "vendas"
        if usuario and not user_is_admin(usuario) and "#" not in frame_url:
            entry = application_entry_url(usuario) or ""
            if entry.startswith("/apps/riob#"):
                frame_url += "#" + entry.partition("#")[2]
        return render_template(
            "integrated_frame.html",
            active_page=active_page,
            app_nome="Rio Branco",
            frame_url=frame_url,
            **portal_context(usuario),
        )
    if subpath == "embed":
        return riob_proxy_response("riob", "", embedded=True)
    if subpath == "original":
        return redirect(url_for("riob_proxy"))
    if subpath == "docs":
        return redirect(url_for("riob_proxy", subpath="docs/"))
    return riob_proxy_response("riob", subpath)


@app.route("/apps/<app_key>/riob", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@app.route("/apps/<app_key>/riob/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@app.route("/apps/<app_key>/riob/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@login_required
def riob_module_proxy(app_key, subpath=""):
    if app_key == "riob-cameras" and not subpath:
        return redirect("/apps/riob-cameras")
    if app_key in LOCAL_RIOB_APPS:
        return local_riob_proxy_response(app_key, subpath)
    if app_key in LOCAL_RIOB_ALIASES:
        target_key, fragment = LOCAL_RIOB_ALIASES[app_key]
        if subpath:
            return local_riob_proxy_response(target_key, subpath)
        return redirect(f"/apps/{target_key}{fragment}")
    if app_key not in RIOB_ROUTE_DEFAULTS:
        return jsonify({"erro": "modulo RioB nao encontrado"}), 404
    return riob_proxy_response(app_key, subpath)


@app.route("/apps/<app_key>")
@login_required
def app_placeholder(app_key):
    if app_key == "riob":
        return redirect(url_for("riob_proxy"))
    if app_key == "riob-cameras":
        usuario = current_user_or_logout()
        return render_template(
            "integrated_frame.html",
            active_page="config",
            app_nome="Câmeras RioB",
            frame_url=url_for("riob_proxy", subpath="monitor/cameras/"),
            **portal_context(usuario),
        )
    if app_key in LOCAL_RIOB_APPS:
        return local_riob_proxy_response(app_key, "")
    if app_key in LOCAL_RIOB_ALIASES:
        target_key, fragment = LOCAL_RIOB_ALIASES[app_key]
        return redirect(f"/apps/{target_key}{fragment}")
    if app_key in RIOB_ROUTE_DEFAULTS:
        return riob_proxy_response(app_key, "")
    selected = next((item for item in list_apps() if item["app_key"] == app_key), None)
    if selected and selected.get("url") and selected["url"] != request.path:
        return redirect(selected["url"])
    return render_template(
        "app_placeholder.html",
        app_key=app_key,
        **portal_context(),
    )


# ---------------------------------------------------------------------------
# Integracao do app Automacao
# ---------------------------------------------------------------------------
def tcp_open(host, port, timeout=0.5):
    import socket

    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def python_bin_for(*candidates):
    for candidate in candidates:
        path = Path(candidate)
        if path.exists():
            return path
    base_venv_python = BASE_DIR / ".venv" / "bin" / "python"
    if base_venv_python.exists():
        return base_venv_python
    return Path(sys.executable)


def log_app_startup_error(app_key, exc):
    _app_startup_errors[app_key] = str(exc)
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    message = f"\n[{timestamp}] Falha ao iniciar {app_key}: {exc}\n"
    try:
        with (BASE_DIR / f"{app_key}.log").open("ab") as log_file:
            log_file.write(message.encode("utf-8", errors="replace"))
    except Exception:
        pass


def mysql_database_url(database):
    user = urllib.parse.quote_plus(DB_CONFIG["user"])
    password = urllib.parse.quote_plus(DB_CONFIG["password"])
    host = DB_CONFIG["host"]
    port = DB_CONFIG["port"]
    return f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}?charset=utf8mb4"


def configured_database_url(env, key):
    value = str(env.get(key) or "").strip()
    if value.lower() in {"", "false", "none", "null"}:
        return ""
    return value


def app_startup_message(app_key, fallback):
    detail = _app_startup_errors.get(app_key)
    log_name = f"{app_key}.log"
    if detail:
        return f"{fallback} Detalhe: {detail}. Log: {log_name}."
    if (BASE_DIR / log_name).exists():
        return f"{fallback} Log: {log_name}."
    return fallback


def ensure_automacao_app():
    """Sobe o app legado de automacao em loopback quando o usuario abre uma tela dele."""
    global _automacao_proc
    if tcp_open("127.0.0.1", AUTOMACAO_PORT):
        _app_startup_errors.pop("automacao", None)
        return True

    with _automacao_lock:
        if tcp_open("127.0.0.1", AUTOMACAO_PORT):
            _app_startup_errors.pop("automacao", None)
            return True
        if _automacao_proc is not None and _automacao_proc.poll() is None:
            time.sleep(0.5)
            ok = tcp_open("127.0.0.1", AUTOMACAO_PORT)
            if ok:
                _app_startup_errors.pop("automacao", None)
            return ok

        if not (AUTOMACAO_DIR / "app.py").exists():
            log_app_startup_error("automacao", f"codigo nao encontrado em {AUTOMACAO_DIR / 'app.py'}")
            return False

        python_bin = python_bin_for(AUTOMACAO_DIR / ".venv" / "bin" / "python")

        env = os.environ.copy()
        env.pop("WERKZEUG_SERVER_FD", None)
        env.pop("WERKZEUG_RUN_MAIN", None)
        env.update({
            "APP_HOST": "127.0.0.1",
            "APP_PORT": str(AUTOMACAO_PORT),
            "APP_DEBUG": "0",
            "DATABASE_PATH": str(AUTOMACAO_DIR / "homologacao.db"),
            "DRIVER_MONITOR_ENABLED": env.get("DRIVER_MONITOR_ENABLED", "1"),
            "PYTHONUNBUFFERED": "1",
        })
        try:
            log_file = (BASE_DIR / "automacao.log").open("ab")
            _automacao_proc = subprocess.Popen(
                [str(python_bin), "app.py"],
                cwd=str(AUTOMACAO_DIR),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        except Exception as exc:
            log_app_startup_error("automacao", exc)
            return False
        attempts = max(1, int(AUTOMACAO_STARTUP_WAIT / 0.25))
        for _ in range(attempts):
            if tcp_open("127.0.0.1", AUTOMACAO_PORT):
                _app_startup_errors.pop("automacao", None)
                return True
            if _automacao_proc.poll() is not None:
                log_app_startup_error(
                    "automacao",
                    f"processo encerrou antes de abrir a porta 127.0.0.1:{AUTOMACAO_PORT} "
                    f"com codigo {_automacao_proc.returncode}",
                )
                return False
            time.sleep(0.25)
        log_app_startup_error(
            "automacao",
            f"processo iniciou, mas a porta 127.0.0.1:{AUTOMACAO_PORT} nao respondeu "
            f"em {AUTOMACAO_STARTUP_WAIT:.0f}s",
        )
    return False


def rewrite_automacao_location(value, prefix="/apps/automacao"):
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme and parsed.netloc:
        if value.startswith(AUTOMACAO_BASE_URL):
            return prefix + parsed.path + (("?" + parsed.query) if parsed.query else "")
        return value
    if value.startswith(prefix):
        return value
    if value.startswith("/"):
        return prefix + value
    return value


def automacao_theme_replacements():
    theme = current_theme_key()
    if theme == "autoblue":
        return {}
    if theme == "fin-blue":
        return {
            "#003366": "#0b1020",
            "#004c99": "#111a33",
            "#b9d7f5": "#aeb7e7",
            "#a60000": "#fb7185",
            "#f4f4f4": "#0b1020",
            "background:white": "background:#111a33",
            "background: white": "background:#111a33",
            "box-shadow:0 0 5px #ccc": "box-shadow:0 12px 40px rgba(0,0,0,.35)",
            "border:1px solid #ddd": "border:1px solid rgba(255,255,255,.16)",
            "color:#555": "color:#aeb7e7",
        }
    if theme == "zapgreen":
        return {
            "#003366": "#07111f",
            "#004c99": "#128c4a",
            "#b9d7f5": "#193246",
            "#a60000": "#f87171",
            "#f4f4f4": "#07111f",
            "background:white": "background:#0d1727",
            "background: white": "background:#0d1727",
            "background-color:white": "background-color:#0d1727",
            "background-color: white": "background-color:#0d1727",
            "box-shadow:0 0 5px #ccc": "box-shadow:0 24px 80px rgba(0,0,0,.35)",
            "border:1px solid #ddd": "border:1px solid rgba(148,163,184,.18)",
            "color:#555": "color:#99a8c2",
        }
    if theme == "pacsred":
        return {
            "#003366": "#2f3742",
            "#004c99": "#8f1d2c",
            "#b9d7f5": "#fff1f2",
            "#a60000": "#c81e3a",
            "#f4f4f4": "#f7f8fb",
            "background:white": "background:#ffffff",
            "background: white": "background:#ffffff",
            "background-color:white": "background-color:#ffffff",
            "background-color: white": "background-color:#ffffff",
            "box-shadow:0 0 5px #ccc": "box-shadow:0 18px 42px rgba(143,29,44,.12)",
            "border:1px solid #ddd": "border:1px solid #e5d3d7",
            "color:#555": "color:#6b7280",
        }
    return {
        "#003366": "#ff9800",
        "#004c99": "#e68900",
        "#b9d7f5": "#fff3e0",
    }


def rewrite_automacao_html(content, prefix="/apps/automacao", apply_theme=True):
    """Ajusta links absolutos do app legado para rodarem sob o prefixo do portal."""
    text = content.decode("utf-8", errors="replace")
    replacements = {
        'href="/': f'href="{prefix}/',
        "href='/": f"href='{prefix}/",
        'src="/': f'src="{prefix}/',
        "src='/": f"src='{prefix}/",
        'action="/': f'action="{prefix}/',
        "action='/": f"action='{prefix}/",
        'fetch("/': f'fetch("{prefix}/',
        "fetch('/": f"fetch('{prefix}/",
        '"/api/': f'"{prefix}/api/',
        "'/api/": f"'{prefix}/api/",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    if apply_theme:
        for source, target in automacao_theme_replacements().items():
            text = text.replace(source, target)
    return text.encode("utf-8")


def automacao_active_page(subpath):
    path = "/" + (subpath or "")
    if path.rstrip("/") == "/documentacao/cadastrar":
        return "cadastros"
    if path.startswith("/documentacao") and configured_client_id() == "rio-branco":
        return "docs"
    if path in {"/", ""} or path.startswith("/tempo-real") or path.startswith("/maquinas"):
        return "dashboards"
    if (
        path.startswith("/motores")
        or path.startswith("/motor")
        or path.startswith("/sensores/drivers")
        or path.startswith("/documentacao")
    ):
        return "cadastros"
    if path.startswith("/alarmes"):
        return "workflow"
    if path.startswith("/historico"):
        return "relatorios"
    if path.startswith("/setores"):
        return "config"
    return "dashboards"


def extract_automacao_page(content):
    """Extrai apenas estilo e conteudo da automacao para inserir no shell NanotechSoft."""
    text = rewrite_automacao_html(content).decode("utf-8", errors="replace")
    style_match = re.search(r"<style>(.*?)</style>", text, flags=re.I | re.S)
    style = style_match.group(1) if style_match else ""
    # O CSS legado de button/table/body nao pode reformatar o cabecalho/menu.
    def scope_rule(match):
        boundary, selectors = match.groups()
        if selectors.strip().startswith("@"):
            return match[0]
        scoped = []
        for selector in selectors.split(","):
            selector = selector.strip()
            scoped.append(".automacao-content" if selector in {"body", ".content"}
                          else ".automacao-content " + selector)
        return boundary + "\n" + ",\n".join(scoped) + " {"
    style = re.sub(r'(^|[{}])\s*([^{}]+?)\s*\{', scope_rule, style)
    if current_theme_key() == "zapgreen":
        style += """
.automacao-page,
.automacao-content {
  background: transparent !important;
  color: #e5eefc;
}
.automacao-content .card,
.automacao-content .panel,
.automacao-content table,
.automacao-content form,
.automacao-content section,
.automacao-content .status-card,
.automacao-content .sensor-card {
  background: #0d1727 !important;
  border-color: rgba(148, 163, 184, 0.18) !important;
  color: #e5eefc !important;
}
.automacao-content input,
.automacao-content select,
.automacao-content textarea {
  background: #07111f !important;
  border-color: rgba(148, 163, 184, 0.24) !important;
  color: #e5eefc !important;
}
.automacao-content th,
.automacao-content button,
.automacao-content .btn {
  background: #128c4a !important;
  color: #ffffff !important;
}
.automacao-content td,
.automacao-content p,
.automacao-content span,
.automacao-content label {
  color: inherit;
}
"""
    if current_theme_key() == "pacsred":
        style += """
.automacao-page,
.automacao-content {
  background: transparent !important;
  color: #2d3038;
}
.automacao-content .card,
.automacao-content .panel,
.automacao-content table,
.automacao-content form,
.automacao-content section,
.automacao-content .status-card,
.automacao-content .sensor-card {
  background: #ffffff !important;
  border-color: #e5d3d7 !important;
  color: #2d3038 !important;
}
.automacao-content input,
.automacao-content select,
.automacao-content textarea {
  background: #ffffff !important;
  border-color: #e5d3d7 !important;
  color: #2d3038 !important;
}
.automacao-content th,
.automacao-content button,
.automacao-content .btn {
  background: #8f1d2c !important;
  color: #ffffff !important;
}
.automacao-content td,
.automacao-content p,
.automacao-content span,
.automacao-content label {
  color: inherit;
}
"""

    content_match = re.search(r'<!-- nanotech-task:start -->(.*?)<!-- nanotech-task:end -->', text, flags=re.S)
    content_match = content_match or re.search(
        r'<div class="content">\s*(.*?)\s*</div>\s*</body>',
        text,
        flags=re.I | re.S,
    )
    app_content = content_match.group(1) if content_match else text
    return style, app_content


def automacao_proxy_response(subpath="", integrated=True):
    if subpath.strip("/") == "documentacao/cadastrar" and request.content_length and request.content_length > 21 * 1024 * 1024:
        return "O PDF deve ter ate 20 MB.", 413
    if not ensure_automacao_app():
        return render_template(
            "app_placeholder.html",
            app_key="automacao",
            erro=app_startup_message("automacao", "Automacao nao iniciou."),
            **portal_context(),
        ), 502

    upstream_path = "/" + (subpath or "")
    query = request.query_string.decode("utf-8", errors="ignore")
    upstream_url = f"{AUTOMACAO_BASE_URL}{upstream_path}"
    if query:
        upstream_url += "?" + query

    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in {"host", "content-length", "connection"}
    }
    data = request.get_data() if request.method in {"POST", "PUT", "PATCH"} else None
    req = urllib.request.Request(upstream_url, data=data, headers=headers, method=request.method)

    # Devolve o 303 ao navegador para evitar reenvio do PDF ao atualizar a tela.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, redirect_req, fp, code, msg, redirect_headers, newurl):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=30) as resp:
            body = resp.read()
            status = resp.status
            content_type = resp.headers.get("Content-Type", "")
            response_headers = []
            for key, value in resp.headers.items():
                if key.lower() in {"content-length", "connection", "transfer-encoding", "content-encoding"}:
                    continue
                if key.lower() == "location":
                    value = rewrite_automacao_location(
                        value,
                        "/apps/automacao" if integrated else "/apps/automacao/original",
                    )
                response_headers.append((key, value))
    except urllib.error.HTTPError as exc:
        body = exc.read()
        status = exc.code
        content_type = exc.headers.get("Content-Type", "")
        response_headers = []
        for key, value in exc.headers.items():
            if key.lower() in {"content-length", "connection", "transfer-encoding", "content-encoding"}:
                continue
            if key.lower() == "location":
                value = rewrite_automacao_location(
                    value,
                    "/apps/automacao" if integrated else "/apps/automacao/original",
                )
            response_headers.append((key, value))

    if "text/html" in content_type and not 300 <= status < 400:
        if integrated:
            style, app_content = extract_automacao_page(body)
            body = render_template(
                "integrated_app.html",
                active_page=automacao_active_page(subpath),
                app_nome="Automacao",
                app_style=style,
                app_content=app_content,
                **portal_context(),
            ).encode("utf-8")
        else:
            body = rewrite_automacao_html(
                body,
                prefix="/apps/automacao/original",
                apply_theme=True,
            )
            body = apply_standalone_theme(body.decode("utf-8", errors="replace")).encode("utf-8")
        response_headers = [
            (k, v)
            for k, v in response_headers
            if k.lower() not in {"content-length", "content-type"}
        ]
        content_type = "text/html; charset=utf-8"
    return Response(body, status=status, headers=response_headers, content_type=content_type)


@app.route("/apps/automacao", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def automacao_proxy_root():
    return automacao_proxy_response("")


@app.route("/apps/automacao/original", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def automacao_original_root():
    return integrated_app_redirect("automacao")


@app.route("/apps/automacao/original/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.route("/apps/automacao/original/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def automacao_original_proxy(subpath):
    return integrated_app_redirect("automacao", subpath)


@app.route("/apps/automacao/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.route("/apps/automacao/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def automacao_proxy(subpath):
    return automacao_proxy_response(subpath)


# ---------------------------------------------------------------------------
# Integracao do app NanoPonto
# ---------------------------------------------------------------------------
def ensure_nanoponto_database():
    conn = mysql.connector.connect(
        host=DB_CONFIG["host"],
        port=DB_CONFIG["port"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
    )
    cur = conn.cursor()
    cur.execute("CREATE DATABASE IF NOT EXISTS nanoponto CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    conn.commit()
    cur.close()
    conn.close()


def ensure_nanoponto_app():
    """Sobe o NanoPonto legado em loopback quando uma tela dele e aberta."""
    global _nanoponto_proc
    if tcp_open("127.0.0.1", NANOPONTO_PORT):
        _app_startup_errors.pop("nanoponto", None)
        return True

    with _nanoponto_lock:
        if tcp_open("127.0.0.1", NANOPONTO_PORT):
            _app_startup_errors.pop("nanoponto", None)
            return True
        if _nanoponto_proc is not None and _nanoponto_proc.poll() is None:
            time.sleep(0.5)
            ok = tcp_open("127.0.0.1", NANOPONTO_PORT)
            if ok:
                _app_startup_errors.pop("nanoponto", None)
            return ok

        if not (NANOPONTO_DIR / "app.py").exists():
            log_app_startup_error("nanoponto", f"codigo nao encontrado em {NANOPONTO_DIR / 'app.py'}")
            return False

        python_bin = python_bin_for(NANOPONTO_DIR / ".venv" / "bin" / "python")
        atestado_upload_dir = NANOPONTO_DIR / "data" / "atestados"
        atestado_upload_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env.pop("WERKZEUG_SERVER_FD", None)
        env.pop("WERKZEUG_RUN_MAIN", None)
        database_url = configured_database_url(env, "NANOPONTO_DATABASE_URL")
        if not database_url:
            try:
                ensure_nanoponto_database()
            except Exception as exc:
                log_app_startup_error("nanoponto", exc)
                return False
            database_url = mysql_database_url("nanoponto")
        env.update({
            "FLASK_APP": "app.py",
            "FLASK_RUN_HOST": "127.0.0.1",
            "FLASK_RUN_PORT": str(NANOPONTO_PORT),
            "NANOPONTO_DATABASE_URL": database_url,
            "NANOPONTO_MYSQL_HOST": DB_CONFIG["host"],
            "NANOPONTO_MYSQL_PORT": str(DB_CONFIG["port"]),
            "NANOPONTO_MYSQL_USER": DB_CONFIG["user"],
            "NANOPONTO_MYSQL_PASSWORD": DB_CONFIG["password"],
            "NANOPONTO_MYSQL_DATABASE": "nanoponto",
            "APP_NAME": "NanoPonto",
            "SECRET_KEY": env.get("NANOPONTO_SECRET_KEY", "nanoponto-dev-key"),
            "ALLOW_SYSTEM_TIME_FALLBACK": env.get("ALLOW_SYSTEM_TIME_FALLBACK", "1"),
            "ATESTADO_UPLOAD_DIR": str(atestado_upload_dir),
        })
        try:
            log_file = (BASE_DIR / "nanoponto.log").open("ab")
            _nanoponto_proc = subprocess.Popen(
                [str(python_bin), "-m", "flask", "run", "--host", "127.0.0.1", "--port", str(NANOPONTO_PORT)],
                cwd=str(NANOPONTO_DIR),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        except Exception as exc:
            log_app_startup_error("nanoponto", exc)
            return False
        for _ in range(40):
            if tcp_open("127.0.0.1", NANOPONTO_PORT):
                _app_startup_errors.pop("nanoponto", None)
                return True
            time.sleep(0.25)
        log_app_startup_error("nanoponto", f"processo iniciou, mas a porta 127.0.0.1:{NANOPONTO_PORT} nao respondeu")
    return False


def nanoponto_prefix(integrated=True):
    return "/apps/nanoponto" if integrated else "/apps/nanoponto/original"


def rewrite_nanoponto_location(value, prefix):
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme and parsed.netloc:
        if value.startswith(NANOPONTO_BASE_URL):
            return prefix + parsed.path + (("?" + parsed.query) if parsed.query else "")
        return value
    if value.startswith(prefix):
        return value
    if value.startswith("/"):
        return prefix + value
    return value


def rewrite_nanoponto_html(content, integrated=True):
    prefix = nanoponto_prefix(integrated)
    text = content.decode("utf-8", errors="replace")
    replacements = {
        'href="/': f'href="{prefix}/',
        "href='/": f"href='{prefix}/",
        'src="/': f'src="{prefix}/',
        "src='/": f"src='{prefix}/",
        'action="/': f'action="{prefix}/',
        "action='/": f"action='{prefix}/",
        'fetch("/': f'fetch("{prefix}/',
        "fetch('/": f"fetch('{prefix}/",
        '"/api/': f'"{prefix}/api/',
        "'/api/": f"'{prefix}/api/",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    if integrated:
        text = text.replace("Cadastro de Funcionario", "Cadastro de Usuarios")
        text = text.replace("Salvar funcionario", "Salvar usuario")
        text = text.replace("Funcionarios cadastrados", "Usuarios cadastrados")
        text = text.replace(">Funcionarios<", ">Usuarios<")
    return apply_standalone_theme(text)


def rewrite_nanoponto_javascript(content, integrated=True):
    prefix = nanoponto_prefix(integrated)
    text = content.decode("utf-8", errors="replace")
    text = re.sub(
        r'activeAdminPanel:\s*"punch-card"',
        'activeAdminPanel: new URLSearchParams(window.location.search).get("panel") || "punch-card"',
        text,
        count=1,
    )
    text = re.sub(
        r'const APP_BASE_PATH = .*?;',
        f'const APP_BASE_PATH = "{prefix}";',
        text,
        count=1,
    )
    return text.encode("utf-8")


def rewrite_nanoponto_css(content):
    text = content.decode("utf-8", errors="replace")
    text += """

body.theme-rio_branco {
  --bg: #f4f6f9;
  --bg-deep: #edf1f5;
  --panel: rgba(255, 255, 255, 0.96);
  --panel-strong: #ff9800;
  --text: #263238;
  --muted: #667085;
  --line: #d9e1ea;
  --accent: #ff9800;
  --accent-strong: #c66900;
  --mint: #fff3e0;
  --radius: 8px;
}

body.theme-autoblue {
  --bg: #f4f8fd;
  --bg-deep: #e6f2ff;
  --panel: rgba(255, 255, 255, 0.96);
  --panel-strong: #003366;
  --text: #263238;
  --muted: #5b6f86;
  --line: #cbd7e6;
  --accent: #003366;
  --accent-strong: #004c99;
  --mint: #e6f2ff;
  --radius: 8px;
}

body.theme-fin-blue {
  --bg: #0b1020;
  --bg-deep: #111a33;
  --panel: rgba(17, 26, 51, 0.92);
  --panel-strong: #111a33;
  --text: #e8ecff;
  --muted: #aeb7e7;
  --line: rgba(255, 255, 255, 0.16);
  --accent: #5eead4;
  --accent-strong: #60a5fa;
  --mint: #132340;
  --radius: 8px;
}

body.theme-pontobege {
  --bg: #f5efe4;
  --bg-deep: #e6dccb;
  --panel: rgba(255, 252, 245, 0.92);
  --panel-strong: #183237;
  --text: #183237;
  --muted: #5f6d63;
  --line: rgba(24, 50, 55, 0.14);
  --accent: #e08b3e;
  --accent-strong: #bb5b2a;
  --mint: #8fc1a9;
  --radius: 8px;
}

body.theme-pacsred {
  --bg: #f7f8fb;
  --bg-deep: #fff1f2;
  --panel: rgba(255, 255, 255, 0.94);
  --panel-strong: #2f3742;
  --text: #2d3038;
  --muted: #6b7280;
  --line: #e5d3d7;
  --accent: #c81e3a;
  --accent-strong: #8f1d2c;
  --mint: #dbeafe;
  --radius: 8px;
}

.notech-integrated-nanoponto .shell {
  width: min(1180px, 100%);
  padding: 0;
}

.notech-integrated-nanoponto .admin-menu,
.notech-integrated-nanoponto .hero {
  display: none !important;
}

.notech-integrated-nanoponto #auth-grid {
  display: none !important;
}

.notech-integrated-nanoponto #app-shell.hidden {
  display: block !important;
}

.notech-integrated-nanoponto .grid,
.notech-integrated-nanoponto .panel {
  margin-bottom: 0;
}
"""
    return text.encode("utf-8")


def extract_nanoponto_integrated(content):
    text = rewrite_nanoponto_html(content, integrated=True)
    link_tags = "\n".join(re.findall(r'<link[^>]+rel=["\']stylesheet["\'][^>]*>', text, flags=re.I))
    style_tags = "\n".join(re.findall(r"<style[^>]*>.*?</style>", text, flags=re.I | re.S))
    body_match = re.search(r"<body[^>]*>(.*?)</body>", text, flags=re.I | re.S)
    body = body_match.group(1) if body_match else text
    content = f"""
{link_tags}
{style_tags}
<div class="nanoponto-app notech-integrated-nanoponto">
  {body}
</div>
"""
    panel = request.args.get("panel") or "punch-card"
    active_pages = {
        "punch-card": "ponto",
        "recent-punches-card": "ponto",
        "bank-card": "ponto",
        "hours-report-card": "ponto",
        "export-card": "ponto",
        "compliance-card": "ponto",
        "employee-card": "ponto",
        "calendar-card": "ponto",
        "justify-card": "workflow",
        "medical-certificate-card": "workflow",
        "agenda-card": "workflow",
        "settings-card": "config",
        "email-card": "config",
    }
    return active_pages.get(panel, "dashboards"), content


def transform_nanoponto_cookie_header(value):
    if not value:
        return value
    parts = []
    for chunk in value.split(";"):
        item = chunk.strip()
        if item.startswith("session="):
            continue
        if item.startswith("nanoponto_session="):
            item = "session=" + item.split("=", 1)[1]
        parts.append(item)
    return "; ".join(parts)


def transform_nanoponto_set_cookie(value):
    if not value:
        return value
    return value.replace("session=", "nanoponto_session=", 1)


def nanoponto_login_payload(usuario):
    if user_is_admin(usuario):
        return {
            "role": "admin",
            "username": "admin",
            "password": os.environ.get("NANOPONTO_ADMIN_PASSWORD", "4625190000100"),
        }
    return {
        "role": "employee",
        "username": os.environ.get("NANOPONTO_DEFAULT_EMPLOYEE_CPF", "06587583903"),
        "password": os.environ.get("NANOPONTO_DEFAULT_EMPLOYEE_PASSWORD", "06587583903"),
    }


def create_nanoponto_session_cookie(usuario):
    if request.cookies.get("nanoponto_session"):
        return None
    payload = json.dumps(nanoponto_login_payload(usuario)).encode("utf-8")
    req = urllib.request.Request(
        f"{NANOPONTO_BASE_URL}/api/auth/login",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw_cookie = resp.headers.get("Set-Cookie", "")
    except Exception:
        return None
    if not raw_cookie:
        return None
    portal_cookie = transform_nanoponto_set_cookie(raw_cookie)
    session_pair = portal_cookie.split(";", 1)[0]
    if "=" not in session_pair:
        return None
    cookie_value = session_pair.split("=", 1)[1]
    return {
        "upstream_cookie": f"session={cookie_value}",
        "set_cookie": portal_cookie,
    }


def nanoponto_proxy_response(subpath="", integrated=True):
    if not ensure_nanoponto_app():
        return render_template(
            "app_placeholder.html",
            app_key="nanoponto",
            erro=app_startup_message("nanoponto", "NanoPonto nao iniciou."),
            **portal_context(),
        ), 502

    usuario = current_user_or_logout()
    auto_session = create_nanoponto_session_cookie(usuario)
    upstream_path = "/" + (subpath or "")
    query = request.query_string.decode("utf-8", errors="ignore")
    upstream_url = f"{NANOPONTO_BASE_URL}{upstream_path}"
    if query:
        upstream_url += "?" + query

    headers = {}
    for key, value in request.headers.items():
        lowered = key.lower()
        if lowered in {"host", "content-length", "connection"}:
            continue
        if lowered == "cookie":
            value = transform_nanoponto_cookie_header(value)
            if auto_session:
                value = (value + "; " if value else "") + auto_session["upstream_cookie"]
        headers[key] = value
    if auto_session and "Cookie" not in headers and "cookie" not in {key.lower() for key in headers}:
        headers["Cookie"] = auto_session["upstream_cookie"]
    data = request.get_data() if request.method in {"POST", "PUT", "PATCH"} else None
    req = urllib.request.Request(upstream_url, data=data, headers=headers, method=request.method)

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read()
            status = resp.status
            content_type = resp.headers.get("Content-Type", "")
            response_headers = []
            for key, value in resp.headers.items():
                lowered = key.lower()
                if lowered in {"content-length", "connection", "transfer-encoding", "content-encoding"}:
                    continue
                if lowered == "location":
                    value = rewrite_nanoponto_location(value, nanoponto_prefix(integrated))
                if lowered == "set-cookie":
                    value = transform_nanoponto_set_cookie(value)
                response_headers.append((key, value))
    except urllib.error.HTTPError as exc:
        body = exc.read()
        status = exc.code
        content_type = exc.headers.get("Content-Type", "")
        response_headers = []
        for key, value in exc.headers.items():
            lowered = key.lower()
            if lowered in {"content-length", "connection", "transfer-encoding", "content-encoding"}:
                continue
            if lowered == "location":
                value = rewrite_nanoponto_location(value, nanoponto_prefix(integrated))
            if lowered == "set-cookie":
                value = transform_nanoponto_set_cookie(value)
            response_headers.append((key, value))

    if auto_session:
        response_headers.append(("Set-Cookie", auto_session["set_cookie"]))

    if "text/html" in content_type:
        if integrated:
            active_page, app_content = extract_nanoponto_integrated(body)
            body = render_template(
                "integrated_app.html",
                active_page=active_page,
                app_nome="NanoPonto",
                app_style="",
                app_content=app_content,
                **portal_context(),
            ).encode("utf-8")
        else:
            body = rewrite_nanoponto_html(body, integrated=False).encode("utf-8")
        response_headers = [
            (k, v)
            for k, v in response_headers
            if k.lower() not in {"content-length", "content-type"}
        ]
        content_type = "text/html; charset=utf-8"
    elif "javascript" in content_type or subpath.endswith(".js"):
        body = rewrite_nanoponto_javascript(body, integrated=integrated)
        response_headers = [(k, v) for k, v in response_headers if k.lower() != "content-length"]
    elif "text/css" in content_type or subpath.endswith(".css"):
        body = rewrite_nanoponto_css(body)
        response_headers = [(k, v) for k, v in response_headers if k.lower() != "content-length"]

    return Response(body, status=status, headers=response_headers, content_type=content_type)


@app.route("/apps/nanoponto", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def nanoponto_proxy_root():
    return nanoponto_proxy_response("")


@app.route("/apps/nanoponto/original", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def nanoponto_original_root():
    return nanoponto_proxy_response("", integrated=False)


@app.route("/apps/nanoponto/original/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.route("/apps/nanoponto/original/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def nanoponto_original_proxy(subpath):
    return nanoponto_proxy_response(subpath, integrated=False)


@app.route("/apps/nanoponto/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.route("/apps/nanoponto/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def nanoponto_proxy(subpath):
    return nanoponto_proxy_response(subpath)


# ---------------------------------------------------------------------------
# Integracao do app Zap
# ---------------------------------------------------------------------------
def ensure_zap_database():
    conn = mysql.connector.connect(
        host=DB_CONFIG["host"],
        port=DB_CONFIG["port"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
    )
    cur = conn.cursor()
    cur.execute("CREATE DATABASE IF NOT EXISTS zap_workflow CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    conn.commit()
    cur.close()
    conn.close()


def zap_database_url():
    return mysql_database_url("zap_workflow")


def ensure_zap_app():
    """Sobe o Zap Workflow em loopback quando uma tela dele e aberta."""
    global _zap_proc
    if tcp_open("127.0.0.1", ZAP_PORT):
        _app_startup_errors.pop("zap", None)
        return True

    with _zap_lock:
        if tcp_open("127.0.0.1", ZAP_PORT):
            _app_startup_errors.pop("zap", None)
            return True
        if _zap_proc is not None and _zap_proc.poll() is None:
            time.sleep(0.5)
            ok = tcp_open("127.0.0.1", ZAP_PORT)
            if ok:
                _app_startup_errors.pop("zap", None)
            return ok

        if (ZAP_DIR / "zap" / "wsgi.py").exists():
            flask_app = "zap.wsgi:app"
            zap_cwd = ZAP_DIR
        elif (ZAP_DIR / "wsgi.py").exists():
            flask_app = "wsgi:app"
            zap_cwd = ZAP_DIR
        else:
            log_app_startup_error("zap", f"codigo nao encontrado em {ZAP_DIR / 'wsgi.py'}")
            return False

        python_bin = python_bin_for(ZAP_DIR / ".venv" / "bin" / "python")
        upload_folder = ZAP_DIR / "instance" / "uploads"
        upload_folder.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env.pop("WERKZEUG_SERVER_FD", None)
        env.pop("WERKZEUG_RUN_MAIN", None)
        database_url = configured_database_url(env, "ZAP_DATABASE_URL")
        if not database_url:
            try:
                ensure_zap_database()
            except Exception as exc:
                log_app_startup_error("zap", exc)
                return False
            database_url = zap_database_url()
        env.update({
            "FLASK_APP": flask_app,
            "SECRET_KEY": env.get("ZAP_SECRET_KEY", "zap-dev-key"),
            "SESSION_COOKIE_NAME": "zap_session",
            "ZAP_DATABASE_URL": database_url,
            "DATABASE_URL": database_url,
            "BOOTSTRAP_ADMIN_NAME": env.get("ZAP_ADMIN_NAME", "Administrador"),
            "BOOTSTRAP_ADMIN_EMAIL": env.get("ZAP_ADMIN_EMAIL", "admin@empresa.com"),
            "BOOTSTRAP_ADMIN_PASSWORD": env.get("ZAP_ADMIN_PASSWORD", "admin"),
            "UPLOAD_FOLDER": str(upload_folder),
            "PUBLIC_BASE_URL": env.get("ZAP_PUBLIC_BASE_URL", ""),
            "GOOGLE_REDIRECT_URI": env.get(
                "ZAP_GOOGLE_REDIRECT_URI",
                f"http://127.0.0.1:{ZAP_PORT}/integrations/google/callback",
            ),
        })
        try:
            log_file = (BASE_DIR / "zap.log").open("ab")
            _zap_proc = subprocess.Popen(
                [str(python_bin), "-m", "flask", "run", "--host", "127.0.0.1", "--port", str(ZAP_PORT)],
                cwd=str(zap_cwd),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        except Exception as exc:
            log_app_startup_error("zap", exc)
            return False
        for _ in range(120):
            if tcp_open("127.0.0.1", ZAP_PORT):
                _app_startup_errors.pop("zap", None)
                return True
            time.sleep(0.25)
        log_app_startup_error("zap", f"processo iniciou, mas a porta 127.0.0.1:{ZAP_PORT} nao respondeu")
    return False


def zap_prefix(integrated=True):
    return "/apps/zap" if integrated else "/apps/zap/original"


def rewrite_zap_location(value, prefix):
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme and parsed.netloc:
        if value.startswith(ZAP_BASE_URL):
            return prefix + parsed.path + (("?" + parsed.query) if parsed.query else "")
        return value
    if value.startswith(prefix):
        return value
    if value.startswith("/"):
        return prefix + value
    return value


def rewrite_zap_document(content, integrated=True):
    prefix = zap_prefix(integrated)
    text = content.decode("utf-8", errors="replace")
    replacements = {
        'href="/': f'href="{prefix}/',
        "href='/": f"href='{prefix}/",
        'src="/': f'src="{prefix}/',
        "src='/": f"src='{prefix}/",
        'action="/': f'action="{prefix}/',
        "action='/": f"action='{prefix}/",
        'fetch("/': f'fetch("{prefix}/',
        "fetch('/": f"fetch('{prefix}/",
        '"/api/': f'"{prefix}/api/',
        "'/api/": f"'{prefix}/api/",
        'data-api-base=""': f'data-api-base="{prefix}"',
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    return apply_standalone_theme(text)


def rewrite_zap_javascript(content, integrated=True):
    text = content.decode("utf-8", errors="replace")
    text = re.sub(
        r'const apiBase = document\.body\.dataset\.apiBase \|\| "";',
        f'const apiBase = document.body.dataset.apiBase || "{zap_prefix(integrated)}";',
        text,
        count=1,
    )
    return text.encode("utf-8")


def rewrite_zap_css(content):
    text = content.decode("utf-8", errors="replace")
    text += """

body.theme-rio_branco {
  --bg: #f4f6f9;
  --bg-2: #ffffff;
  --panel: #ffffff;
  --panel-border: #d9e1ea;
  --text: #263238;
  --muted: #667085;
  --accent: #ff9800;
  --accent-2: #c66900;
  --danger: #c62828;
  --shadow: 0 2px 8px rgba(15, 23, 42, 0.08);
}

body.theme-autoblue {
  --bg: #f4f8fd;
  --bg-2: #e6f2ff;
  --panel: #ffffff;
  --panel-border: #cbd7e6;
  --text: #263238;
  --muted: #5b6f86;
  --accent: #003366;
  --accent-2: #004c99;
  --danger: #a60000;
  --shadow: 0 2px 8px rgba(0, 51, 102, 0.10);
}

body.theme-fin-blue {
  --bg: #0b1020;
  --bg-2: #111a33;
  --panel: rgba(17, 26, 51, 0.92);
  --panel-border: rgba(255, 255, 255, 0.16);
  --text: #e8ecff;
  --muted: #aeb7e7;
  --accent: #5eead4;
  --accent-2: #60a5fa;
  --danger: #fb7185;
  --shadow: 0 12px 40px rgba(0, 0, 0, 0.35);
}

body.theme-pontobege {
  --bg: #f5efe4;
  --bg-2: #fffaf1;
  --panel: rgba(255, 252, 245, 0.94);
  --panel-border: rgba(24, 50, 55, 0.14);
  --text: #183237;
  --muted: #5f6d63;
  --accent: #e08b3e;
  --accent-2: #bb5b2a;
  --danger: #a60000;
  --shadow: 0 18px 40px rgba(47, 55, 45, 0.12);
}

body.theme-zapgreen {
  --bg: #07111f;
  --bg-2: #0d1727;
  --panel: rgba(14, 24, 42, 0.92);
  --panel-border: rgba(148, 163, 184, 0.18);
  --text: #e5eefc;
  --muted: #99a8c2;
  --accent: #25d366;
  --accent-2: #38bdf8;
  --danger: #f87171;
  --shadow: 0 24px 80px rgba(0, 0, 0, 0.35);
}

body.theme-pacsred {
  --bg: #f7f8fb;
  --bg-2: #fff1f2;
  --panel: rgba(255, 255, 255, 0.94);
  --panel-border: #e5d3d7;
  --text: #2d3038;
  --muted: #6b7280;
  --accent: #c81e3a;
  --accent-2: #8f1d2c;
  --danger: #a60000;
  --shadow: 0 18px 42px rgba(143, 29, 44, 0.12);
}

.notech-integrated-zap .shell {
  display: block;
  min-height: 0;
}

.notech-integrated-zap .sidebar {
  display: none !important;
}

.notech-integrated-zap .main {
  padding: 20px;
}

.notech-integrated-zap .hero h1,
.notech-integrated-zap .page-head h1 {
  font-size: 28px;
  line-height: 1.12;
}

.notech-integrated-zap .hero,
.notech-integrated-zap .page-head {
  align-items: center;
}
"""
    return text.encode("utf-8")


def extract_zap_integrated(content, subpath):
    text = rewrite_zap_document(content, integrated=True)
    link_tags = "\n".join(re.findall(r'<link[^>]+rel=["\']stylesheet["\'][^>]*>', text, flags=re.I))
    style_tags = "\n".join(re.findall(r"<style[^>]*>.*?</style>", text, flags=re.I | re.S))
    body_match = re.search(r"<body([^>]*)>(.*?)</body>", text, flags=re.I | re.S)
    body_attrs = body_match.group(1) if body_match else ""
    body = body_match.group(2) if body_match else text
    body = re.sub(r'<audio\b.*?</audio>', "", body, flags=re.I | re.S)
    app_content = f"""
{link_tags}
{style_tags}
<div class="zap-app notech-integrated-zap" {body_attrs}>
  {body}
</div>
"""
    path = "/" + (subpath or "")
    if path.startswith("/settings"):
        active_page = "config"
    elif path.startswith("/calendar") or path.startswith("/agenda"):
        active_page = "cadastros"
    elif path.startswith("/docs"):
        active_page = "config"
    else:
        active_page = "workflow"
    return active_page, app_content


def transform_zap_cookie_header(value):
    if not value:
        return value
    parts = []
    for chunk in value.split(";"):
        item = chunk.strip()
        if item.startswith("session="):
            continue
        parts.append(item)
    return "; ".join(parts)


def transform_zap_set_cookie(value):
    if not value:
        return value
    if value.startswith("session="):
        return value.replace("session=", "zap_session=", 1)
    return value


def create_zap_session_cookie(usuario):
    if request.cookies.get("zap_session"):
        return None
    payload = urllib.parse.urlencode({
        "email": os.environ.get("ZAP_ADMIN_EMAIL", "admin@empresa.com"),
        "password": os.environ.get("ZAP_ADMIN_PASSWORD", "admin"),
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{ZAP_BASE_URL}/login",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(NoRedirect)
        with opener.open(req, timeout=20) as resp:
            raw_cookie = resp.headers.get("Set-Cookie", "")
    except urllib.error.HTTPError as exc:
        if exc.code not in {301, 302, 303, 307, 308}:
            return None
        raw_cookie = exc.headers.get("Set-Cookie", "")
    except Exception:
        return None
    if not raw_cookie:
        return None
    portal_cookie = transform_zap_set_cookie(raw_cookie)
    session_pair = portal_cookie.split(";", 1)[0]
    if "=" not in session_pair:
        return None
    cookie_value = session_pair.split("=", 1)[1]
    return {
        "upstream_cookie": f"zap_session={cookie_value}",
        "set_cookie": portal_cookie,
    }


def zap_proxy_response(subpath="", integrated=True, require_portal_login=True):
    if not ensure_zap_app():
        if not require_portal_login:
            return Response(app_startup_message("zap", "Zap nao iniciou."), status=502, content_type="text/plain; charset=utf-8")
        return render_template(
            "app_placeholder.html",
            app_key="zap",
            erro=app_startup_message("zap", "Zap nao iniciou."),
            **portal_context(),
        ), 502

    usuario = current_user_or_logout() if require_portal_login else None
    auto_session = create_zap_session_cookie(usuario) if require_portal_login else None
    upstream_path = "/" + (subpath or "")
    query = request.query_string.decode("utf-8", errors="ignore")
    upstream_url = f"{ZAP_BASE_URL}{upstream_path}"
    if query:
        upstream_url += "?" + query

    headers = {}
    for key, value in request.headers.items():
        lowered = key.lower()
        if lowered in {"host", "content-length", "connection"}:
            continue
        if lowered == "cookie":
            value = transform_zap_cookie_header(value)
            if auto_session:
                value = (value + "; " if value else "") + auto_session["upstream_cookie"]
        headers[key] = value
    if auto_session and "cookie" not in {key.lower() for key in headers}:
        headers["Cookie"] = auto_session["upstream_cookie"]

    data = request.get_data() if request.method in {"POST", "PUT", "PATCH", "DELETE"} else None
    req = urllib.request.Request(upstream_url, data=data, headers=headers, method=request.method)

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read()
            status = resp.status
            content_type = resp.headers.get("Content-Type", "")
            response_headers = []
            for key, value in resp.headers.items():
                lowered = key.lower()
                if lowered in {"content-length", "connection", "transfer-encoding", "content-encoding"}:
                    continue
                if lowered == "location":
                    value = rewrite_zap_location(value, zap_prefix(integrated))
                if lowered == "set-cookie":
                    value = transform_zap_set_cookie(value)
                response_headers.append((key, value))
    except urllib.error.HTTPError as exc:
        body = exc.read()
        status = exc.code
        content_type = exc.headers.get("Content-Type", "")
        response_headers = []
        for key, value in exc.headers.items():
            lowered = key.lower()
            if lowered in {"content-length", "connection", "transfer-encoding", "content-encoding"}:
                continue
            if lowered == "location":
                value = rewrite_zap_location(value, zap_prefix(integrated))
            if lowered == "set-cookie":
                value = transform_zap_set_cookie(value)
            response_headers.append((key, value))

    if auto_session:
        response_headers.append(("Set-Cookie", auto_session["set_cookie"]))

    if "text/html" in content_type:
        if not require_portal_login:
            response_headers = [(k, v) for k, v in response_headers if k.lower() != "content-length"]
        elif integrated:
            active_page, app_content = extract_zap_integrated(body, subpath)
            body = render_template(
                "integrated_app.html",
                active_page=active_page,
                app_nome="Zap",
                app_style="",
                app_content=app_content,
                **portal_context(usuario),
            ).encode("utf-8")
        else:
            body = rewrite_zap_document(body, integrated=False).encode("utf-8")
        response_headers = [(k, v) for k, v in response_headers if k.lower() not in {"content-length", "content-type"}]
        content_type = "text/html; charset=utf-8"
    elif "javascript" in content_type or subpath.endswith(".js"):
        body = rewrite_zap_javascript(body, integrated=integrated)
        response_headers = [(k, v) for k, v in response_headers if k.lower() != "content-length"]
    elif "text/css" in content_type or subpath.endswith(".css"):
        body = rewrite_zap_css(body)
        response_headers = [(k, v) for k, v in response_headers if k.lower() != "content-length"]

    return Response(body, status=status, headers=response_headers, content_type=content_type)


@app.route("/apps/zap/webhooks/whatsapp", methods=["GET", "POST"])
def zap_public_webhook_proxy():
    return zap_proxy_response("webhooks/whatsapp", require_portal_login=False)


@app.route("/apps/zap/public/uploads/<path:subpath>", methods=["GET"])
def zap_public_uploads_proxy(subpath):
    return zap_proxy_response(f"public/uploads/{subpath}", require_portal_login=False)


@app.route("/apps/zap", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def zap_proxy_root():
    return zap_proxy_response("")


@app.route("/apps/zap/original", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def zap_original_root():
    return zap_proxy_response("", integrated=False)


@app.route("/apps/zap/original/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.route("/apps/zap/original/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def zap_original_proxy(subpath):
    return zap_proxy_response(subpath, integrated=False)


@app.route("/apps/zap/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.route("/apps/zap/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def zap_proxy(subpath):
    return zap_proxy_response(subpath)


# ---------------------------------------------------------------------------
# Integracao do app NanoStore
# ---------------------------------------------------------------------------
def ensure_nanostore_database():
    conn = mysql.connector.connect(
        host=DB_CONFIG["host"],
        port=DB_CONFIG["port"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
    )
    cur = conn.cursor()
    cur.execute("CREATE DATABASE IF NOT EXISTS nanostore CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    conn.commit()
    cur.close()
    conn.close()


def nanostore_database_url():
    return mysql_database_url("nanostore")


def ensure_nanostore_app():
    """Sobe o NanoStore em loopback quando uma tela dele e aberta."""
    global _nanostore_proc
    if tcp_open("127.0.0.1", NANOSTORE_PORT):
        _app_startup_errors.pop("nanostore", None)
        return True

    with _nanostore_lock:
        if tcp_open("127.0.0.1", NANOSTORE_PORT):
            _app_startup_errors.pop("nanostore", None)
            return True
        if _nanostore_proc is not None and _nanostore_proc.poll() is None:
            time.sleep(0.5)
            ok = tcp_open("127.0.0.1", NANOSTORE_PORT)
            if ok:
                _app_startup_errors.pop("nanostore", None)
            return ok

        if not (NANOSTORE_DIR / "wsgi.py").exists():
            log_app_startup_error("nanostore", f"codigo nao encontrado em {NANOSTORE_DIR / 'wsgi.py'}")
            return False

        python_bin = python_bin_for(NANOSTORE_DIR / ".venv" / "bin" / "python")
        env = os.environ.copy()
        env.pop("WERKZEUG_SERVER_FD", None)
        env.pop("WERKZEUG_RUN_MAIN", None)
        database_url = configured_database_url(env, "NANOSTORE_DATABASE_URL")
        if not database_url:
            try:
                ensure_nanostore_database()
            except Exception as exc:
                log_app_startup_error("nanostore", exc)
                return False
            database_url = nanostore_database_url()
        env.update({
            "FLASK_APP": "wsgi:app",
            "SECRET_KEY": env.get("NANOSTORE_SECRET_KEY", "nanostore-dev-key"),
            "NANOSTORE_DATABASE_URL": database_url,
            "DATABASE_URL": database_url,
            "HOST": "127.0.0.1",
            "PORT": str(NANOSTORE_PORT),
            "FLASK_DEBUG": "false",
            "APP_CERT_DIR": str(NANOSTORE_DIR / "certs"),
            "PUBLIC_BASE_URL": env.get("NANOSTORE_PUBLIC_BASE_URL", ""),
            "ENABLE_HTTPS": env.get("NANOSTORE_ENABLE_HTTPS", "1"),
            "HTTP_PORT": env.get("NANOSTORE_HTTP_PORT", "5600"),
            "HTTPS_PORT": env.get("NANOSTORE_HTTPS_PORT", "443"),
            "CERT_APP_HOSTS": env.get("NANOSTORE_CERT_APP_HOSTS", ""),
            "APP_CA_CERT_PATH": env.get("NANOSTORE_CA_CERT_PATH", ""),
            "APP_HTTPS_CERT_PATH": env.get("NANOSTORE_HTTPS_CERT_PATH", ""),
        })
        try:
            log_file = (BASE_DIR / "nanostore.log").open("ab")
            _nanostore_proc = subprocess.Popen(
                [str(python_bin), "-m", "flask", "run", "--host", "127.0.0.1", "--port", str(NANOSTORE_PORT)],
                cwd=str(NANOSTORE_DIR),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        except Exception as exc:
            log_app_startup_error("nanostore", exc)
            return False
        for _ in range(240):
            if tcp_open("127.0.0.1", NANOSTORE_PORT):
                _app_startup_errors.pop("nanostore", None)
                return True
            time.sleep(0.25)
        log_app_startup_error("nanostore", f"processo iniciou, mas a porta 127.0.0.1:{NANOSTORE_PORT} nao respondeu")
    return False


def rewrite_nanostore_location(value, prefix):
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme and parsed.netloc:
        if value.startswith(NANOSTORE_BASE_URL):
            return prefix + parsed.path + (("?" + parsed.query) if parsed.query else "")
        return value
    if value.startswith(prefix):
        return value
    if value.startswith("/"):
        return prefix + value
    return value


def nanostore_navigation_bridge():
    return """
<script>
(function() {
  var aliases = {
    dashboard: "inicio",
    inicio: "inicio",
    workflow: "workflow",
    cadastros: "cadastros",
    compras: "lancamentos",
    financeiro: "lancamentos",
    lancamentos: "lancamentos",
    relatorios: "relatorios",
    config: "configuracao",
    configuracao: "configuracao"
  };

  function activateFromHash() {
    var raw = (window.location.hash || "").replace(/^#/, "");
    if (!raw) return;
    var key = raw.split(":")[0];
    var target = aliases[key] || key;
    var button = document.querySelector('.menu-link[data-target="' + target + '"]');
    if (button) button.click();
  }

  window.addEventListener("load", function() { setTimeout(activateFromHash, 80); });
  window.addEventListener("hashchange", activateFromHash);
})();
</script>
"""


def rewrite_nanostore_html(content, integrated=True):
    prefix = "/apps/nanostore" if integrated else "/apps/nanostore/original"
    text = content.decode("utf-8", errors="replace")
    replacements = {
        'href="/': f'href="{prefix}/',
        "href='/": f"href='{prefix}/",
        'src="/': f'src="{prefix}/',
        "src='/": f"src='{prefix}/",
        'action="/': f'action="{prefix}/',
        "action='/": f"action='{prefix}/",
        'fetch("/': f'fetch("{prefix}/',
        "fetch('/": f"fetch('{prefix}/",
        'data-api="/': f'data-api="{prefix}/',
        'data-source="/': f'data-source="{prefix}/',
        'postJson("/': f'postJson("{prefix}/',
        "`/api/": f"`{prefix}/api/",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    text = inject_before_body_close(text, nanostore_navigation_bridge())
    return apply_standalone_theme(text)


def rewrite_nanostore_css(content):
    text = content.decode("utf-8", errors="replace")
    text += """

body[class*="theme-"] {
  background: var(--bg, #f4f6f9);
  color: var(--text, inherit);
}

.notech-integrated-nanostore .shell {
  display: block;
  min-height: 0;
}

.notech-integrated-nanostore .sidebar {
  display: none !important;
}

.notech-integrated-nanostore .page {
  padding: 20px;
}
"""
    return text.encode("utf-8")


def extract_nanostore_integrated(content):
    text = rewrite_nanostore_html(content, integrated=True)
    link_tags = "\n".join(re.findall(r'<link[^>]+rel=["\']stylesheet["\'][^>]*>', text, flags=re.I))
    style_tags = "\n".join(re.findall(r"<style[^>]*>.*?</style>", text, flags=re.I | re.S))
    body_match = re.search(r"<body([^>]*)>(.*?)</body>", text, flags=re.I | re.S)
    body_attrs = body_match.group(1) if body_match else ""
    body = body_match.group(2) if body_match else text
    app_content = f"""
{link_tags}
{style_tags}
<div class="nanostore-app notech-integrated-nanostore" {body_attrs}>
  {body}
</div>
"""
    return "dashboards", app_content


def nanostore_proxy_response(subpath="", integrated=True):
    if not ensure_nanostore_app():
        return render_template(
            "app_placeholder.html",
            app_key="nanostore",
            erro=app_startup_message("nanostore", "NanoStore nao iniciou."),
            **portal_context(),
        ), 502

    upstream_path = "/" + (subpath or "")
    query = request.query_string.decode("utf-8", errors="ignore")
    upstream_url = f"{NANOSTORE_BASE_URL}{upstream_path}"
    if query:
        upstream_url += "?" + query

    usuario = current_user_or_logout()
    headers = {key: value for key, value in request.headers.items() if key.lower() not in {"host", "content-length", "connection"}}
    headers["X-Forwarded-Host"] = request.host
    headers["X-Forwarded-Proto"] = request.headers.get("X-Forwarded-Proto", request.scheme)
    headers["X-Forwarded-Prefix"] = "/apps/nanostore" if integrated else "/apps/nanostore/original"
    headers["X-Portal-Usuario-Id"] = str((usuario or {}).get("id") or "")
    headers["X-Portal-Usuario-Login"] = str((usuario or {}).get("login") or "")
    headers["X-Portal-Usuario-Perfil"] = str((usuario or {}).get("perfil") or "usuario")
    headers["X-NanoStore-Perfil"] = str((usuario or {}).get("nanostore_perfil") or "")
    data = request.get_data() if request.method in {"POST", "PUT", "PATCH", "DELETE"} else None
    req = urllib.request.Request(upstream_url, data=data, headers=headers, method=request.method)

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read()
            status = resp.status
            content_type = resp.headers.get("Content-Type", "")
            response_headers = []
            for key, value in resp.headers.items():
                lowered = key.lower()
                if lowered in {"content-length", "connection", "transfer-encoding", "content-encoding"}:
                    continue
                if lowered == "location":
                    value = rewrite_nanostore_location(value, "/apps/nanostore" if integrated else "/apps/nanostore/original")
                response_headers.append((key, value))
    except urllib.error.HTTPError as exc:
        body = exc.read()
        status = exc.code
        content_type = exc.headers.get("Content-Type", "")
        response_headers = []
        for key, value in exc.headers.items():
            lowered = key.lower()
            if lowered in {"content-length", "connection", "transfer-encoding", "content-encoding"}:
                continue
            if lowered == "location":
                value = rewrite_nanostore_location(value, "/apps/nanostore" if integrated else "/apps/nanostore/original")
            response_headers.append((key, value))

    if "text/html" in content_type:
        if integrated:
            active_page, app_content = extract_nanostore_integrated(body)
            body = render_template(
                "integrated_app.html",
                active_page=active_page,
                app_nome="NanoStore",
                app_style="",
                app_content=app_content,
                **portal_context(),
            ).encode("utf-8")
        else:
            body = rewrite_nanostore_html(body, integrated=False).encode("utf-8")
        response_headers = [(k, v) for k, v in response_headers if k.lower() not in {"content-length", "content-type"}]
        content_type = "text/html; charset=utf-8"
    elif "text/css" in content_type or subpath.endswith(".css"):
        body = rewrite_nanostore_css(body)
        response_headers = [(k, v) for k, v in response_headers if k.lower() != "content-length"]

    return Response(body, status=status, headers=response_headers, content_type=content_type)


@app.route("/apps/nanostore", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def nanostore_proxy_root():
    return nanostore_proxy_response("")


@app.route("/apps/nanostore/original", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def nanostore_original_root():
    return nanostore_proxy_response("", integrated=False)


@app.route("/apps/nanostore/original/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.route("/apps/nanostore/original/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def nanostore_original_proxy(subpath):
    return nanostore_proxy_response(subpath, integrated=False)


@app.route("/apps/nanostore/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.route("/apps/nanostore/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@login_required
def nanostore_proxy(subpath):
    return nanostore_proxy_response(subpath)


# Integracao de apps estaticos Nanotech
# ---------------------------------------------------------------------------
STATIC_APP_DIRS = {
    "gpsmusical": GPSMUSICAL_DIR,
    "bpa": BPA_DIR,
    "tatoo": TATOO_DIR,
    "sped": SPED_DIR,
    "tecnologia": TECNOLOGIA_DIR,
    "impressoras": IMPRESSORAS_DIR,
    "chamados": CHAMADOS_DIR,
}

STATIC_APP_INDEX = {
    "gpsmusical": "index.html",
    "bpa": "index.html",
    "tatoo": "index.html",
    "sped": "index.html",
    "tecnologia": "index.html",
    "impressoras": "index.html",
    "chamados": "index.html",
}

STATIC_APP_NAMES = {
    "gpsmusical": "GPS Musical",
    "bpa": "BPA",
    "tatoo": "Tatoo",
    "sped": "SPED Fiscal",
    "tecnologia": "Tecnologia",
    "impressoras": "Impressoras",
    "chamados": "Chamados",
}


def static_app_active_page(app_key, subpath):
    if app_key == "gpsmusical":
        return "dashboards"
    if app_key in {"bpa", "tatoo"}:
        return "cadastros"
    if app_key == "sped":
        view = str(request.args.get("view") or "dashboard") if has_request_context() else "dashboard"
        return {
            "groups": "cadastros",
            "details": "relatorios",
            "compare": "relatorios",
            "sales": "relatorios",
            "taxpanel": "relatorios",
            "imports": "import_export",
            "settings": "config",
        }.get(view, "dashboards")
    if app_key == "tecnologia":
        return "dashboards"
    if app_key == "impressoras":
        fragment = str(request.args.get("view") or "").strip().lower()
        return {"historico": "relatorios", "gerenciar": "config", "monitor": "monitor"}.get(fragment, "workflow")
    if app_key == "chamados":
        view = str(request.args.get("view") or "chamados").strip().lower()
        return {
            "dashboard": "dashboards",
            "documentos": "docs" if configured_client_id() == "rio-branco" else "cadastros",
            "historico": "relatorios",
            "servicos": "relatorios",
        }.get(view, "workflow")
    return "dashboards"


def static_app_file(app_key, subpath=""):
    if app_key not in STATIC_APP_DIRS:
        return None
    if app_key == "gpsmusical" and subpath.startswith("shared/"):
        path = (NANOTECH_SHARED_DIR / subpath.replace("shared/", "", 1)).resolve()
        try:
            path.relative_to(NANOTECH_SHARED_DIR.resolve())
            return path
        except ValueError:
            return None
    base = STATIC_APP_DIRS[app_key].resolve()
    requested = subpath or STATIC_APP_INDEX[app_key]
    path = (base / requested).resolve()
    try:
        path.relative_to(base)
    except ValueError:
        return None
    return path


def rewrite_static_app_paths(text, app_key, integrated=True):
    prefix = f"/apps/{app_key}" if integrated else f"/apps/{app_key}/original"
    text = text.lstrip("\ufeff")
    replacements = {
        'href="./': f'href="{prefix}/',
        "href='./": f"href='{prefix}/",
        'src="./': f'src="{prefix}/',
        "src='./": f"src='{prefix}/",
        'href="prontuario.css"': f'href="{prefix}/prontuario.css"',
        'src="prontuario.js"': f'src="{prefix}/prontuario.js"',
        'href="../shared/': f'href="{prefix}/shared/',
        'src="../shared/': f'src="{prefix}/shared/',
        'href="/"': 'href="/"',
        'href="/api/': f'href="{prefix}/api/',
        'fetch("/api/': f'fetch("{prefix}/api/',
        "fetch('/api/": f"fetch('{prefix}/api/",
        'api("/api/': f'api("{prefix}/api/',
        "api('/api/": f"api('{prefix}/api/",
        "api(`/api/": f"api(`{prefix}/api/",
        'const API_CONFIG_URL = "/api/gps/config";': f'const API_CONFIG_URL = "{prefix}/api/gps/config";',
        'const API_CONFIG_TEST_URL = "/api/gps/config/test-database";': f'const API_CONFIG_TEST_URL = "{prefix}/api/gps/config/test-database";',
        'const API_BACKUPS_URL = "/api/gps/backups";': f'const API_BACKUPS_URL = "{prefix}/api/gps/backups";',
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    return text


def static_app_navigation_bridge(app_key):
    if app_key != "gpsmusical":
        return ""
    return """
<script>
(function() {
  var tabs = { biblioteca: "biblioteca", editor: "editor", view: "view", docs: "docs", config: "config", backup: "backup" };
  function activateFromHash() {
    var raw = (window.location.hash || "").replace(/^#/, "");
    if (!raw) return;
    var key = raw.indexOf("docs") === 0 ? "docs" : raw.split(":")[0];
    var target = tabs[key];
    if (!target) return;
    if (typeof window.UI_showTab === "function") { window.UI_showTab(target); return; }
    var button = document.querySelector('[data-tab="' + target + '"]');
    if (button) button.click();
  }
  window.addEventListener("load", function() { window.setTimeout(activateFromHash, 80); });
  window.addEventListener("hashchange", activateFromHash);
})();
</script>
"""


def rewrite_static_app_html(text, app_key, integrated=True):
    text = rewrite_static_app_paths(text, app_key, integrated=integrated)
    text = inject_before_body_close(text, static_app_navigation_bridge(app_key))
    return apply_standalone_theme(text)


def scope_sped_css(css_text):
    """Confina o CSS legado ao conteudo importado, sem afetar o shell."""
    def scoped_selector(selector):
        selector = selector.strip()
        if selector in {":root", "body"}:
            return ".static-sped"
        if selector.startswith("body"):
            return ".static-sped" + selector[4:]
        return ".static-sped " + selector

    def replace(match):
        boundary, spacing, selectors = match.groups()
        scoped = ",".join(scoped_selector(item) for item in selectors.split(","))
        return boundary + spacing + scoped + "{"

    return re.sub(r"(^|[{}])(\s*)([^@{}][^{}]*?)\{", replace, css_text)


def extract_static_app_integrated(html_text, app_key, subpath=""):
    # Estes modulos usam as variaveis do tema do shell. Injetar o tema
    # standalone aqui reaplicava CSS global aos botoes e ao cabecalho.
    text = (rewrite_static_app_paths(html_text, app_key, integrated=True)
            if app_key in {"tecnologia", "impressoras", "chamados"}
            else rewrite_static_app_html(html_text, app_key, integrated=True))
    if app_key == "sped":
        text = re.sub(r"<header>.*?</header>", "", text, count=1, flags=re.I | re.S)
        text = re.sub(r'<nav class="nav">.*?</nav>', "", text, count=1, flags=re.I | re.S)
    link_tags = "\n".join(re.findall(r'<link[^>]+rel=["\']stylesheet["\'][^>]*>', text, flags=re.I))
    styles = re.findall(r"<style[^>]*>(.*?)</style>", text, flags=re.I | re.S)
    if app_key == "sped":
        styles = [scope_sped_css(style) for style in styles]
    style_tags = "\n".join(f"<style>{style}</style>" for style in styles)
    body_match = re.search(r"<body([^>]*)>(.*?)</body>", text, flags=re.I | re.S)
    body_attrs = body_match.group(1) if body_match else ""
    body = body_match.group(2) if body_match else text
    theme_overrides = "" if app_key != "sped" else """
<style>
.static-sped { color: inherit; background: transparent; }
.static-sped main { width: 100%; max-width: none; margin: 0; padding: 0; }
.static-sped .panel, .static-sped .card, .static-sped .group-modal-box {
  color: inherit; background: var(--surface); border-color: var(--line);
}
.static-sped input, .static-sped select {
  color: inherit; background: var(--surface); border-color: var(--line);
}
.static-sped button { background: var(--accent); }
.static-sped button:hover, .static-sped button.active { background: var(--accent-dark); }
.static-sped button.secondary { color: inherit; background: var(--accent-soft); }
.static-sped button.danger { background: var(--danger); color: #fff; }
.static-sped .progress > div { background: var(--accent); }
.static-sped small, .static-sped .muted, .static-sped .hint, .static-sped label { color: var(--muted); }
.static-sped th, .static-sped .nfe-link { color: var(--accent-dark); }
.static-sped th, .static-sped td { border-color: var(--line); }
</style>
"""
    content = f"""
{link_tags}
{style_tags}
{theme_overrides}
<div class="static-imported-app static-{html_lib.escape(app_key)}" {body_attrs}>
  {body}
</div>
"""
    return static_app_active_page(app_key, subpath), content


def integrated_app_redirect(app_key, subpath=""):
    """Aliases antigos conservam destino, filtros e metodo dentro do portal."""
    if subpath:
        endpoint = "automacao_proxy" if app_key == "automacao" else app_key + "_static"
        target = url_for(endpoint, subpath=subpath)
    else:
        endpoint = "automacao_proxy_root" if app_key == "automacao" else app_key + "_static_root"
        target = url_for(endpoint)
    if request.query_string:
        target += "?" + request.query_string.decode("utf-8", errors="replace")
    return redirect(target, code=307)


def static_app_response(app_key, subpath="", integrated=True):
    path = static_app_file(app_key, subpath)
    if not path or not path.exists() or path.is_dir():
        return Response("Arquivo nao encontrado.", status=404, content_type="text/plain; charset=utf-8")

    if path.suffix.lower() in {".html", ".htm"}:
        text = path.read_text(encoding="utf-8", errors="replace")
        if app_key == "tecnologia":
            resources = allowed_resources_for_app(current_user_or_logout(), app_key)
            text = text.replace('class="techApp"', 'class="techApp" data-resources="'
                                + html_lib.escape(json.dumps(resources), quote=True) + '"', 1)
        if integrated:
            active_page, app_content = extract_static_app_integrated(text, app_key, subpath)
            return render_template(
                "integrated_app.html",
                active_page=active_page,
                app_nome=STATIC_APP_NAMES[app_key],
                app_style="",
                app_content=app_content,
                **portal_context(),
            )
        return rewrite_static_app_html(text, app_key, integrated=False)

    if path.suffix.lower() == ".js":
        text = path.read_text(encoding="utf-8", errors="replace")
        text = rewrite_static_app_paths(text, app_key, integrated=integrated)
        return Response(text, content_type="text/javascript; charset=utf-8")

    return send_from_directory(path.parent, path.name)


@app.route("/apps/gpsmusical")
@login_required
def gpsmusical_static_root():
    return static_app_response("gpsmusical")


@app.route("/apps/gpsmusical/original")
@login_required
def gpsmusical_original_root():
    return static_app_response("gpsmusical", integrated=False)


@app.route("/apps/gpsmusical/original/<path:subpath>")
@login_required
def gpsmusical_original_static(subpath):
    return static_app_response("gpsmusical", subpath, integrated=False)


@app.route("/apps/gpsmusical/<path:subpath>")
@login_required
def gpsmusical_static(subpath):
    return static_app_response("gpsmusical", subpath)


@app.route("/apps/bpa")
@login_required
def bpa_static_root():
    return static_app_response("bpa")


@app.route("/apps/bpa/original")
@login_required
def bpa_original_root():
    return static_app_response("bpa", integrated=False)


@app.route("/apps/bpa/original/<path:subpath>")
@login_required
def bpa_original_static(subpath):
    return static_app_response("bpa", subpath, integrated=False)


@app.route("/apps/bpa/<path:subpath>")
@login_required
def bpa_static(subpath):
    return static_app_response("bpa", subpath)


@app.route("/apps/tatoo")
@login_required
def tatoo_static_root():
    return static_app_response("tatoo")


@app.route("/apps/tatoo/original")
@login_required
def tatoo_original_root():
    return static_app_response("tatoo", integrated=False)


@app.route("/apps/tatoo/original/<path:subpath>")
@login_required
def tatoo_original_static(subpath):
    return static_app_response("tatoo", subpath, integrated=False)


@app.route("/apps/tatoo/<path:subpath>")
@login_required
def tatoo_static(subpath):
    return static_app_response("tatoo", subpath)


@app.route("/apps/sped")
@login_required
def sped_static_root():
    return static_app_response("sped")


def sped_api_access(usuario, *resources):
    if user_is_admin(usuario):
        return True
    grants = get_user_permissions(usuario).get("sped", set())
    return "*" in grants or bool(set(resources).intersection(grants))


def validate_sped_base(payload):
    if not isinstance(payload, dict):
        raise ValueError("Base SPED invalida.")
    period = str(payload.get("period") or "")
    tax_id = re.sub(r"\D", "", str(payload.get("companyTaxId") or ""))
    if not re.fullmatch(r"\d{4}-\d{2}", period) or not 8 <= len(tax_id) <= 20:
        raise ValueError("Empresa ou periodo do SPED invalido.")
    list_keys = ("docs", "tax", "products", "apuration", "inventory", "production", "inputs", "saleItems")
    if any(not isinstance(payload.get(key), list) for key in list_keys):
        raise ValueError("Base SPED incompleta.")
    if any(len(payload[key]) > 100000 for key in list_keys):
        raise ValueError("Base SPED excede o limite de registros por bloco.")
    serialized = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(serialized.encode("utf-8")) > 64 * 1024 * 1024:
        raise ValueError("Base SPED excede 64 MB apos o processamento.")
    return tax_id, period, str(payload.get("company") or "")[:255], str(payload.get("name") or "")[:255], serialized


def validate_sped_groups(value):
    if not isinstance(value, dict) or len(value) > 500:
        raise ValueError("Agrupamentos SPED invalidos.")
    result = {}
    total = 0
    for raw_name, raw_items in value.items():
        name = str(raw_name).strip()
        if not name or len(name) > 180 or not isinstance(raw_items, list):
            raise ValueError("Agrupamento SPED invalido.")
        items = []
        for raw_item in raw_items:
            item = str(raw_item).strip()
            if not item or len(item) > 255:
                raise ValueError("Produto de agrupamento SPED invalido.")
            if item not in items:
                items.append(item)
        total += len(items)
        if total > 20000:
            raise ValueError("Agrupamentos SPED excedem 20.000 associacoes.")
        result[name] = items
    return result


def validate_sped_settings(value):
    if not isinstance(value, dict) or len(value) > 150:
        raise ValueError("Regimes tributarios SPED invalidos.")
    result = {}
    allowed_regimes = {"", "real", "presumido", "simples", "outro"}
    allowed_pis = {"", "nao_cumulativo", "cumulativo", "simples", "misto"}
    for year, entry in value.items():
        if not re.fullmatch(r"20\d{2}", str(year)) or not isinstance(entry, dict):
            raise ValueError("Exercicio tributario SPED invalido.")
        regime, pis = str(entry.get("regime") or ""), str(entry.get("pis") or "")
        if regime not in allowed_regimes or pis not in allowed_pis:
            raise ValueError("Configuracao tributaria SPED invalida.")
        result[str(year)] = {"regime": regime, "pis": pis}
    return result


@app.route("/apps/sped/api/base", methods=["GET", "POST", "DELETE"])
@login_required
def sped_api_base():
    usuario = current_user_or_logout()
    if request.method == "GET":
        if not sped_api_access(usuario, "dashboard", "importar", "analise", "comparativo", "transacoes", "tributos", "grupos", "config"):
            return jsonify({"erro": "recurso nao liberado para este usuario"}), 403
        conn = get_auth_conn(); cur = conn.cursor(dictionary=True)
        try:
            cur.execute("SELECT base_json FROM sped_bases ORDER BY periodo,empresa_cnpj")
            bases_json = ",".join(row["base_json"] for row in cur.fetchall())
            cur.execute("SELECT grupos_json,regimes_json FROM sped_configuracoes WHERE id=1")
            settings = cur.fetchone() or {}
            payload = ('{"format":"sped-multianual-v3","data":[' + bases_json
                       + '],"productGroups":' + (settings.get("grupos_json") or "{}")
                       + ',"settings":' + (settings.get("regimes_json") or "{}") + '}')
            return Response(payload, content_type="application/json; charset=utf-8")
        finally:
            cur.close(); conn.close()
    if not sped_api_access(usuario, "importar"):
        return jsonify({"erro": "importacao SPED nao liberada para este usuario"}), 403
    conn = get_auth_conn(); cur = conn.cursor()
    try:
        if request.method == "DELETE":
            tax_id = re.sub(r"\D", "", request.args.get("empresa_cnpj", ""))
            period = request.args.get("periodo", "")
            if tax_id or period:
                if not tax_id or not re.fullmatch(r"\d{4}-\d{2}", period):
                    return jsonify({"erro": "Empresa ou periodo do SPED invalido."}), 400
                cur.execute("DELETE FROM sped_bases WHERE empresa_cnpj=%s AND periodo=%s", (tax_id, period))
            else:
                cur.execute("DELETE FROM sped_bases")
            removed = cur.rowcount
            conn.commit()
            return jsonify(ok=True, removidos=max(0, int(removed or 0)))
        tax_id, period, company, filename, serialized = validate_sped_base(request.get_json(silent=True))
        cur.execute("""INSERT INTO sped_bases
            (empresa_cnpj,periodo,empresa,arquivo,base_json,importado_por_id)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE empresa=VALUES(empresa),arquivo=VALUES(arquivo),
            base_json=VALUES(base_json),importado_por_id=VALUES(importado_por_id),atualizado_em=CURRENT_TIMESTAMP""",
            (tax_id, period, company, filename, serialized, usuario.get("id")))
        conn.commit()
        return jsonify(ok=True, periodo=period, empresa_cnpj=tax_id)
    except ValueError as exc:
        conn.rollback()
        return jsonify({"erro": str(exc)}), 400
    except Exception:
        conn.rollback()
        app.logger.exception("Falha ao persistir base SPED")
        return jsonify({"erro": "Nao foi possivel persistir a base SPED."}), 500
    finally:
        cur.close(); conn.close()


@app.put("/apps/sped/api/configuracoes")
@login_required
def sped_api_configuracoes():
    usuario = current_user_or_logout()
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"erro": "Configuracao SPED invalida."}), 400
    try:
        groups = validate_sped_groups(payload["productGroups"]) if "productGroups" in payload else None
        settings = validate_sped_settings(payload["settings"]) if "settings" in payload else None
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400
    if groups is None and settings is None:
        return jsonify({"erro": "Nenhuma configuracao SPED informada."}), 400
    if groups is not None and not sped_api_access(usuario, "grupos"):
        return jsonify({"erro": "agrupamentos SPED nao liberados para este usuario"}), 403
    if settings is not None and not sped_api_access(usuario, "config"):
        return jsonify({"erro": "regimes SPED nao liberados para este usuario"}), 403
    conn = get_auth_conn(); cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT grupos_json,regimes_json FROM sped_configuracoes WHERE id=1")
        current = cur.fetchone() or {"grupos_json": "{}", "regimes_json": "{}"}
        groups_json = json.dumps(groups, ensure_ascii=False) if groups is not None else current["grupos_json"]
        settings_json = json.dumps(settings, ensure_ascii=False) if settings is not None else current["regimes_json"]
        cur.execute("""INSERT INTO sped_configuracoes (id,grupos_json,regimes_json,atualizado_por_id)
            VALUES (1,%s,%s,%s) ON DUPLICATE KEY UPDATE grupos_json=VALUES(grupos_json),
            regimes_json=VALUES(regimes_json),atualizado_por_id=VALUES(atualizado_por_id),atualizado_em=CURRENT_TIMESTAMP""",
            (groups_json, settings_json, usuario.get("id")))
        conn.commit()
        return jsonify(ok=True)
    except Exception:
        conn.rollback()
        app.logger.exception("Falha ao persistir configuracoes SPED")
        return jsonify({"erro": "Nao foi possivel persistir as configuracoes SPED."}), 500
    finally:
        cur.close(); conn.close()


@app.route("/apps/sped/original", defaults={"subpath": ""})
@app.route("/apps/sped/original/<path:subpath>")
@login_required
def sped_original_static(subpath):
    return integrated_app_redirect("sped", subpath)


@app.route("/apps/sped/<path:subpath>")
@login_required
def sped_static(subpath):
    return static_app_response("sped", subpath)


# ---------------------------------------------------------------------------
# Chamados: requisicoes, manutencoes e base de solucoes
# ---------------------------------------------------------------------------
CHAMADO_CATEGORIAS = (
    "TI", "PREDIAL", "ELETRICA", "HIDRAULICA", "MECANICA", "SEGURANCA", "OUTROS",
)
CHAMADO_PRIORIDADES = ("BAIXA", "MEDIA", "ALTA", "CRITICA")
CHAMADO_STATUS = (
    "ABERTO", "TRIAGEM", "EM_ATENDIMENTO", "AGUARDANDO",
    "RESOLVIDO", "FECHADO", "CANCELADO",
)
CHAMADO_INTERVENCAO_TIPOS = ("COMENTARIO", "TRABALHO", "DIAGNOSTICO", "SOLUCAO", "STATUS")
CHAMADO_AGENDA_TIPOS = ("TAREFA", "ORCAMENTO", "REUNIAO", "RETORNO", "OUTRO")
CHAMADO_AGENDA_STATUS = ("PENDENTE", "CONCLUIDA", "CANCELADA")
CHAMADO_CONKY_ACTIVE_STATUS = tuple(CHAMADO_TO_CONKY)
CHAMADO_CONKY_FILE = Path(os.environ.get(
    "CHAMADOS_KANBAN_FILE",
    "/srv/conky/kanban-tasks.json",
))
if not CHAMADO_CONKY_FILE.is_absolute():
    CHAMADO_CONKY_FILE = BASE_DIR / CHAMADO_CONKY_FILE
RIO_BRANCO_SEED_USER_LOGINS = ("riob", "junior", "rebeca")
RIO_BRANCO_SEED_DEVICE_HOSTS = (
    "1.1.1.1", "192.168.200.1", "192.168.200.254", "192.168.200.121",
    "192.168.200.138", "192.168.200.147", "192.168.200.196",
    "192.168.200.110", "192.168.200.210", "192.168.200.12",
    "192.168.200.21", "192.168.200.136", "192.168.200.184",
    "192.168.200.122", "192.168.200.197",
)
CHAMADO_DOCUMENT_EXTENSIONS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".md",
    ".doc", ".docx", ".xls", ".xlsx", ".csv", ".odt", ".ods",
}
CHAMADO_MAX_DOCUMENT_BYTES = 15 * 1024 * 1024


def chamado_optional_int(value):
    if value in (None, "", 0, "0"):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError("referencia invalida")
    if number <= 0:
        raise ValueError("referencia invalida")
    return number


def chamado_text(value, max_length=None):
    text = str(value or "").strip()
    if max_length and len(text) > max_length:
        raise ValueError(f"texto excede {max_length} caracteres")
    return text


def chamado_choice(value, allowed, label, default=None):
    normalized = chamado_text(value or default).upper()
    if normalized not in allowed:
        raise ValueError(f"{label} invalido")
    return normalized


def chamado_public_row(row):
    if not row:
        return None
    return {
        "id": int(row["id"]),
        "protocol": row.get("protocolo") or "",
        "title": row.get("titulo") or "",
        "description": row.get("descricao") or "",
        "category": row.get("categoria") or "OUTROS",
        "subcategory": row.get("subcategoria") or "",
        "priority": row.get("prioridade") or "MEDIA",
        "status": row.get("status") or "ABERTO",
        "location": row.get("localizacao") or "",
        "symptoms": row.get("sintomas") or "",
        "rootCause": row.get("causa_raiz") or "",
        "resolution": row.get("solucao_resumo") or "",
        "requesterId": int(row["solicitante_id"]) if row.get("solicitante_id") else None,
        "requesterName": row.get("solicitante_nome") or "",
        "assigneeId": int(row["responsavel_id"]) if row.get("responsavel_id") else None,
        "assigneeName": row.get("responsavel_nome") or "",
        "createdById": int(row["criado_por_id"]) if row.get("criado_por_id") else None,
        "createdByName": row.get("criado_por_nome") or "",
        "deviceId": int(row["dispositivo_id"]) if row.get("dispositivo_id") else None,
        "deviceName": row.get("dispositivo_nome") or "",
        "deviceType": row.get("dispositivo_tipo") or "",
        "deviceHost": row.get("dispositivo_host") or "",
        "minutesSpent": int(row.get("minutos_gastos") or 0),
        "interventionCount": int(row.get("intervencoes_count") or 0),
        "documentCount": int(row.get("documentos_count") or 0),
        "createdAt": technology_db_timestamp_iso(row.get("created_at")),
        "updatedAt": technology_db_timestamp_iso(row.get("updated_at")),
        "closedAt": technology_db_timestamp_iso(row.get("encerrado_em")) if row.get("encerrado_em") else "",
    }


CHAMADO_SELECT = """
    SELECT c.*,
           solicitante.nome AS solicitante_nome,
           responsavel.nome AS responsavel_nome,
           criador.nome AS criado_por_nome,
           dispositivo.nome AS dispositivo_nome,
           dispositivo.tipo AS dispositivo_tipo,
           dispositivo.host AS dispositivo_host,
           COALESCE((SELECT SUM(i.minutos_gastos) FROM chamados_intervencoes i WHERE i.chamado_id=c.id), 0) AS minutos_gastos,
           (SELECT COUNT(*) FROM chamados_intervencoes i WHERE i.chamado_id=c.id) AS intervencoes_count,
           (SELECT COUNT(*) FROM chamados_documentos doc WHERE doc.chamado_id=c.id) AS documentos_count
    FROM chamados c
    LEFT JOIN usuarios solicitante ON solicitante.id=c.solicitante_id
    LEFT JOIN usuarios responsavel ON responsavel.id=c.responsavel_id
    LEFT JOIN usuarios criador ON criador.id=c.criado_por_id
    LEFT JOIN tecnologia_dispositivos dispositivo ON dispositivo.id=c.dispositivo_id
"""


def get_chamado(chamado_id):
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(CHAMADO_SELECT + " WHERE c.id=%s", (int(chamado_id),))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row


def chamado_conky_enabled():
    return not CLOUD_READ_ONLY and as_bool(os.environ.get("CHAMADOS_KANBAN_ENABLED"), False)


def _create_chamado_from_conky(cur, task):
    title = chamado_text(task.get("text"))[:180]
    if not title:
        raise ValueError("a tarefa do Conky precisa de um titulo")
    status = CONKY_TO_CHAMADO[task["status"]]
    temporary = "TMP-" + hashlib.sha256(os.urandom(24)).hexdigest()[:20]
    cur.execute(
        """
        INSERT INTO chamados
            (protocolo, titulo, descricao, categoria, prioridade, status)
        VALUES (%s,%s,%s,'TI','MEDIA',%s)
        """,
        (temporary, title, "Tarefa criada no Kanban do Conky.", status),
    )
    chamado_id = int(cur.lastrowid)
    protocol = f"CH-{dt.datetime.now(dt.UTC).year}-{chamado_id:06d}"
    cur.execute("UPDATE chamados SET protocolo=%s WHERE id=%s", (protocol, chamado_id))
    cur.execute(
        """
        INSERT INTO chamados_intervencoes
            (chamado_id, tipo, descricao, status_novo)
        VALUES (%s,'STATUS','Chamado criado pelo Kanban do Conky.',%s)
        """,
        (chamado_id, status),
    )
    cur.execute(
        """
        INSERT INTO chamados_conky_sync (chamado_id, sync_key, tarefa_id)
        VALUES (%s,%s,%s)
        """,
        (chamado_id, task["syncKey"], task["id"]),
    )
    return chamado_id


def _update_chamado_from_conky(cur, task, ticket):
    current_status = str(ticket.get("status") or "ABERTO")
    current_title = str(ticket.get("titulo") or "")
    synced_status = str(task.get("syncedStatus") or "")
    synced_text = str(task.get("syncedText") or "")
    status_changed = (
        (bool(synced_status) and task["status"] != synced_status)
        or (not synced_status and CHAMADO_TO_CONKY.get(current_status) != task["status"])
    )
    text_changed = (
        (bool(synced_text) and task["text"] != synced_text)
        or (not synced_text and task["text"] != current_title)
    )
    if not status_changed and not text_changed:
        return False

    new_status = CONKY_TO_CHAMADO[task["status"]] if status_changed else current_status
    new_title = chamado_text(task["text"])[:180] if text_changed else current_title
    cur.execute(
        "UPDATE chamados SET titulo=%s, status=%s, encerrado_em=NULL WHERE id=%s",
        (new_title, new_status, int(ticket["id"])),
    )
    descriptions = []
    if status_changed:
        descriptions.append(f"Status alterado pelo Conky de {current_status} para {new_status}.")
    if text_changed:
        descriptions.append("Titulo atualizado pelo Kanban do Conky.")
    cur.execute(
        """
        INSERT INTO chamados_intervencoes
            (chamado_id, tipo, descricao, status_anterior, status_novo)
        VALUES (%s,%s,%s,%s,%s)
        """,
        (
            int(ticket["id"]),
            "STATUS" if status_changed else "COMENTARIO",
            " ".join(descriptions),
            current_status,
            new_status,
        ),
    )
    return True


def _recover_chamado_conky_links(tasks, linked_rows):
    linked_by_key = {row["sync_key"]: row for row in linked_rows}
    linked_by_ticket = {int(row["id"]): row for row in linked_rows}
    linked_by_task_id = {}
    linked_by_title = {}
    for row in linked_rows:
        task_id = str(row.get("tarefa_id") or "")
        if task_id:
            linked_by_task_id.setdefault(task_id, []).append(row)
        title = str(row.get("titulo") or "").strip().casefold()
        if title and row.get("status") in CHAMADO_CONKY_ACTIVE_STATUS:
            linked_by_title.setdefault(title, []).append(row)

    claimed_keys = {task["syncKey"] for task in tasks if task["syncKey"] in linked_by_key}
    recovered = 0
    for task in tasks:
        if task["syncKey"] in linked_by_key:
            continue
        title = str(task.get("text") or "").strip().casefold()
        candidate = None
        ticket_id = chamado_optional_int(task.get("ticketId"))
        if ticket_id and ticket_id in linked_by_ticket:
            candidate = linked_by_ticket[ticket_id]
        if not candidate:
            same_id = [
                row for row in linked_by_task_id.get(str(task.get("id") or ""), [])
                if str(row.get("titulo") or "").strip().casefold() == title
            ]
            if len(same_id) == 1:
                candidate = same_id[0]
        if not candidate:
            same_title = linked_by_title.get(title, [])
            if len(same_title) == 1:
                candidate = same_title[0]
        if not candidate or candidate["sync_key"] in claimed_keys:
            continue
        task["syncKey"] = candidate["sync_key"]
        task["ticketId"] = int(candidate["id"])
        claimed_keys.add(candidate["sync_key"])
        recovered += 1
    return linked_by_key, recovered


def sync_chamados_conky(task_file=None):
    path = Path(task_file or CHAMADO_CONKY_FILE)
    result = {"created": 0, "updated": 0, "exported": 0, "recovered": 0, "tasks": 0}
    with _chamados_conky_lock, task_file_lock(path):
        tasks = load_task_file_unlocked(path)
        conn = get_conn()
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute(
                """
                SELECT sync.sync_key, sync.tarefa_id, c.id, c.protocolo, c.titulo,
                       c.status, c.created_at, c.updated_at
                FROM chamados_conky_sync sync
                INNER JOIN chamados c ON c.id=sync.chamado_id
                """
            )
            linked_rows = cur.fetchall()
            linked_by_key, result["recovered"] = _recover_chamado_conky_links(tasks, linked_rows)

            # A chave precisa chegar ao disco antes do INSERT. Se o processo cair
            # depois do commit, a proxima rodada encontra o mesmo vinculo.
            if result["recovered"] or any(task["syncKey"] not in linked_by_key for task in tasks):
                save_task_file_unlocked(path, tasks)

            for task in tasks:
                ticket = linked_by_key.get(task["syncKey"])
                if ticket:
                    if ticket["status"] in CHAMADO_CONKY_ACTIVE_STATUS:
                        result["updated"] += int(_update_chamado_from_conky(cur, task, ticket))
                    continue
                chamado_id = _create_chamado_from_conky(cur, task)
                linked_by_key[task["syncKey"]] = {
                    "id": chamado_id,
                    "sync_key": task["syncKey"],
                    "tarefa_id": task["id"],
                    "status": CONKY_TO_CHAMADO[task["status"]],
                    "titulo": task["text"][:180],
                }
                result["created"] += 1
            conn.commit()

            cur.execute(
                """
                SELECT c.id, c.protocolo, c.titulo, c.status, c.created_at, c.updated_at,
                       sync.sync_key, sync.tarefa_id
                FROM chamados c
                LEFT JOIN chamados_conky_sync sync ON sync.chamado_id=c.id
                WHERE c.status IN ('ABERTO','TRIAGEM','EM_ATENDIMENTO','AGUARDANDO')
                ORDER BY FIELD(c.prioridade,'CRITICA','ALTA','MEDIA','BAIXA'),
                         c.updated_at DESC, c.id DESC
                """
            )
            active_tickets = cur.fetchall()
            for ticket in active_tickets:
                if ticket.get("sync_key"):
                    continue
                sync_key = new_sync_key()
                cur.execute(
                    """
                    INSERT INTO chamados_conky_sync (chamado_id, sync_key, tarefa_id)
                    VALUES (%s,%s,'')
                    """,
                    (int(ticket["id"]), sync_key),
                )
                ticket["sync_key"] = sync_key
                ticket["tarefa_id"] = ""
                result["exported"] += 1
            conn.commit()

            tasks_by_key = {task["syncKey"]: task for task in tasks}
            final_tasks = []
            for ticket in active_tickets:
                existing = tasks_by_key.get(ticket["sync_key"], {})
                # O numero mostrado pelo Conky e o ID real do chamado. Isso evita
                # que "tarefa 12" aponte para outro chamado depois de reordenar,
                # remover duplicatas ou reabrir registros.
                task_id = str(ticket["id"])
                used_ids = {item["id"] for item in final_tasks}
                if not task_id.isdigit() or task_id in used_ids:
                    task_id = next_task_id(final_tasks + tasks)
                    while task_id in used_ids:
                        task_id = str(int(task_id) + 1)
                conky_status = CHAMADO_TO_CONKY[ticket["status"]]
                title = str(ticket.get("titulo") or "")
                ticket_updated = timestamp_text(ticket.get("updated_at"))
                snapshots_unchanged = all((
                    existing.get("syncedStatus") == conky_status,
                    existing.get("syncedText") == title,
                    existing.get("ticketUpdatedAt") == ticket_updated,
                ))
                synced_at = int(existing.get("syncedAt") or 0) if snapshots_unchanged else int(time.time())
                final_tasks.append({
                    "id": task_id,
                    "status": conky_status,
                    "text": title,
                    "created": int(existing.get("created") or timestamp_epoch(ticket.get("created_at"))),
                    "updated": int(existing.get("updated") or timestamp_epoch(ticket.get("updated_at"))),
                    "syncKey": ticket["sync_key"],
                    "ticketId": int(ticket["id"]),
                    "protocol": str(ticket.get("protocolo") or ""),
                    "syncedStatus": conky_status,
                    "syncedText": title,
                    "ticketUpdatedAt": ticket_updated,
                    "syncedAt": synced_at,
                })
                cur.execute(
                    """
                    UPDATE chamados_conky_sync
                    SET tarefa_id=%s,
                        sincronizado_em=IF(tarefa_id<>%s, UTC_TIMESTAMP(), sincronizado_em)
                    WHERE chamado_id=%s
                    """,
                    (task_id, task_id, int(ticket["id"])),
                )
            conn.commit()
            if final_tasks != tasks:
                save_task_file_unlocked(path, final_tasks)
            result["tasks"] = len(final_tasks)
            return result
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()
            conn.close()


def chamado_public_intervention(row):
    return {
        "id": int(row["id"]),
        "type": row.get("tipo") or "COMENTARIO",
        "description": row.get("descricao") or "",
        "minutesSpent": int(row.get("minutos_gastos") or 0),
        "previousStatus": row.get("status_anterior") or "",
        "newStatus": row.get("status_novo") or "",
        "resolution": row.get("solucao_aplicada") or "",
        "authorId": int(row["autor_id"]) if row.get("autor_id") else None,
        "authorName": row.get("autor_nome") or "Sistema",
        "createdAt": technology_db_timestamp_iso(row.get("created_at")),
    }


def chamado_public_document(row):
    document_id = int(row["id"])
    return {
        "id": document_id,
        "ticketId": int(row["chamado_id"]) if row.get("chamado_id") else None,
        "deviceId": int(row["dispositivo_id"]) if row.get("dispositivo_id") else None,
        "deviceName": row.get("dispositivo_nome") or "",
        "category": row.get("categoria") or "GERAL",
        "title": row.get("titulo") or "",
        "description": row.get("descricao") or "",
        "fileName": row.get("nome_arquivo") or "",
        "mimeType": row.get("mime_type") or "",
        "sizeBytes": int(row.get("tamanho_bytes") or 0),
        "externalUrl": row.get("url_externa") or "",
        "downloadUrl": f"/apps/chamados/api/documents/{document_id}/download",
        "createdByName": row.get("criado_por_nome") or "",
        "createdAt": technology_db_timestamp_iso(row.get("created_at")),
    }


def chamado_datetime_utc(value, label):
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return value
        return value.astimezone(dt.UTC).replace(tzinfo=None)
    text = chamado_text(value, 80)
    if not text:
        raise ValueError(f"informe {label}")
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} invalido") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo("America/Sao_Paulo"))
    return parsed.astimezone(dt.UTC).replace(tzinfo=None)


def chamado_email_recipients(value):
    recipients = []
    for item in re.split(r"[,;\n]+", chamado_text(value, 1000)):
        email = item.strip().lower()
        if not email:
            continue
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            raise ValueError(f"e-mail destinatario invalido: {email}")
        if email not in recipients:
            recipients.append(email)
    if not recipients:
        raise ValueError("informe ao menos um e-mail destinatario")
    return recipients


def chamado_public_agenda(row):
    return {
        "id": int(row["id"]),
        "ticketId": int(row["chamado_id"]) if row.get("chamado_id") else None,
        "ticketProtocol": row.get("protocolo") or "",
        "ticketTitle": row.get("chamado_titulo") or "",
        "type": row.get("tipo") or "TAREFA",
        "title": row.get("titulo") or "",
        "description": row.get("descricao") or "",
        "scheduledAt": technology_db_timestamp_iso(row.get("agendado_em")),
        "notifyAt": technology_db_timestamp_iso(row.get("avisar_em")),
        "recipients": [item.strip() for item in str(row.get("destinatarios") or "").split(",") if item.strip()],
        "status": row.get("status") or "PENDENTE",
        "emailSentAt": technology_db_timestamp_iso(row.get("email_enviado_em")) if row.get("email_enviado_em") else "",
        "lastError": row.get("ultimo_erro") or "",
        "attempts": int(row.get("tentativas") or 0),
        "createdByName": row.get("criado_por_nome") or "",
        "createdAt": technology_db_timestamp_iso(row.get("created_at")),
        "updatedAt": technology_db_timestamp_iso(row.get("updated_at")),
    }


CHAMADO_AGENDA_SELECT = """
    SELECT agenda.*, chamado.protocolo, chamado.titulo AS chamado_titulo,
           criador.nome AS criado_por_nome
    FROM chamados_agenda agenda
    LEFT JOIN chamados chamado ON chamado.id=agenda.chamado_id
    LEFT JOIN usuarios criador ON criador.id=agenda.criado_por_id
"""


def get_chamado_agenda_item(agenda_id):
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(CHAMADO_AGENDA_SELECT + " WHERE agenda.id=%s", (int(agenda_id),))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row


def send_chamado_agenda_email(item):
    config = technology_email_config()
    recipients = chamado_email_recipients(item.get("destinatarios"))
    if not config["host"] or not config["sender"] or (config["user"] and not config["password"]):
        raise RuntimeError("SMTP não configurado: informe servidor, remetente e credencial")
    scheduled_at = item.get("agendado_em")
    if isinstance(scheduled_at, dt.datetime):
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=dt.UTC)
        local_schedule = scheduled_at.astimezone(ZoneInfo("America/Sao_Paulo"))
        schedule_label = local_schedule.strftime("%d/%m/%Y às %H:%M")
    else:
        schedule_label = str(scheduled_at or "")
    lines = [
        f"Lembrete de {str(item.get('tipo') or 'TAREFA').replace('_', ' ').lower()}.",
        "",
        f"Título: {item.get('titulo') or ''}",
        f"Data e hora: {schedule_label}",
    ]
    if item.get("descricao"):
        lines.extend(("", f"Descrição: {item['descricao']}"))
    if item.get("protocolo"):
        lines.extend(("", f"Chamado relacionado: {item['protocolo']} - {item.get('chamado_titulo') or ''}"))
    public_url = str(os.environ.get("CHAMADOS_PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if public_url:
        lines.extend(("", f"Abrir agenda: {public_url}/apps/chamados?view=agenda"))
    message = EmailMessage()
    message["Subject"] = f"[Chamados] Lembrete: {item.get('titulo') or 'tarefa agendada'}"
    message["From"] = config["sender"]
    message["To"] = ", ".join(recipients)
    message.set_content("\n".join(lines))
    context = ssl.create_default_context()
    if config["port"] == 465:
        client = smtplib.SMTP_SSL(config["host"], config["port"], timeout=15, context=context)
    else:
        client = smtplib.SMTP(config["host"], config["port"], timeout=15)
    with client:
        if config["port"] != 465 and config["useTls"]:
            client.starttls(context=context)
        if config["user"]:
            client.login(config["user"], config["password"])
        client.send_message(message)
    return recipients


def process_chamados_agenda_notifications(limit=20):
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        CHAMADO_AGENDA_SELECT + """
        WHERE agenda.status='PENDENTE'
          AND agenda.email_enviado_em IS NULL
          AND agenda.avisar_em<=UTC_TIMESTAMP()
          AND (agenda.ultima_tentativa_em IS NULL
               OR agenda.ultima_tentativa_em<=UTC_TIMESTAMP() - INTERVAL 15 MINUTE)
        ORDER BY agenda.avisar_em, agenda.id
        LIMIT %s
        """,
        (max(1, min(int(limit), 100)),),
    )
    due_items = cur.fetchall()
    cur.close()
    conn.close()
    sent = 0
    for item in due_items:
        claim_conn = get_conn()
        claim_cur = claim_conn.cursor()
        claim_cur.execute(
            """
            UPDATE chamados_agenda
            SET ultima_tentativa_em=UTC_TIMESTAMP(), tentativas=tentativas+1
            WHERE id=%s AND status='PENDENTE' AND email_enviado_em IS NULL
              AND (ultima_tentativa_em IS NULL
                   OR ultima_tentativa_em<=UTC_TIMESTAMP() - INTERVAL 15 MINUTE)
            """,
            (int(item["id"]),),
        )
        claimed = claim_cur.rowcount == 1
        claim_conn.commit()
        claim_cur.close()
        claim_conn.close()
        if not claimed:
            continue
        try:
            send_chamado_agenda_email(item)
            error = ""
        except Exception as exc:
            error = technology_smtp_error_message(exc)[:500]
            print(f"[chamados] lembrete {item['id']} não enviado: {error}", file=sys.stderr)
        result_conn = get_conn()
        result_cur = result_conn.cursor()
        if error:
            result_cur.execute(
                "UPDATE chamados_agenda SET ultimo_erro=%s WHERE id=%s",
                (error, int(item["id"])),
            )
        else:
            result_cur.execute(
                """
                UPDATE chamados_agenda
                SET email_enviado_em=UTC_TIMESTAMP(), ultimo_erro=''
                WHERE id=%s AND email_enviado_em IS NULL
                """,
                (int(item["id"]),),
            )
            sent += int(result_cur.rowcount == 1)
        result_conn.commit()
        result_cur.close()
        result_conn.close()
    return sent


def _chamados_agenda_loop():
    interval = max(15, int(os.environ.get("CHAMADOS_AGENDA_INTERVAL_SECONDS", "60")))
    while True:
        try:
            ensure_database()
            process_chamados_agenda_notifications()
        except Exception as exc:
            print(f"[chamados] falha no agendador: {type(exc).__name__}: {exc}", file=sys.stderr)
        time.sleep(interval)


def start_chamados_agenda_scheduler(force=False):
    global _chamados_agenda_thread
    if CLOUD_READ_ONLY:
        return
    enabled = as_bool(os.environ.get("CHAMADOS_AGENDA_ENABLED"), False)
    autostart = as_bool(os.environ.get("CHAMADOS_AGENDA_AUTOSTART"), False)
    if not enabled or (not force and not autostart):
        return
    with _chamados_agenda_lock:
        if _chamados_agenda_thread and _chamados_agenda_thread.is_alive():
            return
        _chamados_agenda_thread = threading.Thread(
            target=_chamados_agenda_loop,
            name="chamados-agenda",
            daemon=True,
        )
        _chamados_agenda_thread.start()


def _chamados_conky_loop():
    interval = max(5, int(os.environ.get("CHAMADOS_KANBAN_INTERVAL_SECONDS", "10")))
    while True:
        try:
            ensure_database()
            sync_chamados_conky()
        except Exception as exc:
            print(f"[chamados] falha ao sincronizar Conky: {type(exc).__name__}: {exc}", file=sys.stderr)
        time.sleep(interval)


def start_chamados_conky_scheduler():
    global _chamados_conky_thread
    if not chamado_conky_enabled():
        return
    with _chamados_conky_lock:
        if _chamados_conky_thread and _chamados_conky_thread.is_alive():
            return
        _chamados_conky_thread = threading.Thread(
            target=_chamados_conky_loop,
            name="chamados-conky",
            daemon=True,
        )
        _chamados_conky_thread.start()


def chamado_tokenize(*values):
    stopwords = {
        "a", "ao", "aos", "as", "com", "como", "da", "das", "de", "do", "dos",
        "e", "em", "na", "nas", "no", "nos", "o", "os", "ou", "para", "por",
        "que", "se", "sem", "um", "uma", "foi", "esta", "este", "isso",
    }
    normalized = unicodedata.normalize("NFKD", " ".join(str(value or "") for value in values))
    normalized = normalized.encode("ascii", "ignore").decode("ascii").lower()
    return {
        token for token in re.findall(r"[a-z0-9]{3,}", normalized)
        if token not in stopwords
    }


def chamado_similar_suggestions(
    text="", category="", subcategory="", device_id=None, exclude_id=None, browse_history=False,
):
    query_tokens = chamado_tokenize(text, category, subcategory)
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    if browse_history:
        sql = CHAMADO_SELECT + " WHERE COALESCE(TRIM(c.solucao_resumo), '')<>''"
    else:
        sql = CHAMADO_SELECT + " WHERE c.status IN ('RESOLVIDO', 'FECHADO')"
    params = []
    if exclude_id:
        sql += " AND c.id<>%s"
        params.append(int(exclude_id))
    sql += " ORDER BY c.updated_at DESC LIMIT 250"
    cur.execute(sql, tuple(params))
    rows = cur.fetchall()

    selected_device_type = ""
    if device_id:
        cur.execute("SELECT tipo FROM tecnologia_dispositivos WHERE id=%s", (int(device_id),))
        device_row = cur.fetchone()
        selected_device_type = (device_row or {}).get("tipo") or ""

    has_filters = bool(query_tokens or category or subcategory or device_id)
    scored = []
    for row in rows:
        row_tokens = chamado_tokenize(
            row.get("titulo"), row.get("descricao"), row.get("sintomas"),
            row.get("causa_raiz"), row.get("solucao_resumo"), row.get("subcategoria"),
        )
        common = query_tokens & row_tokens
        union = query_tokens | row_tokens
        score = len(common) * 2 + ((len(common) / len(union)) * 12 if union else 0)
        reasons = []
        if browse_history and not has_filters:
            score = 3
            reasons.append("solução registrada")
        if category and row.get("categoria") == category:
            score += 6
            reasons.append("mesma categoria")
        if subcategory and row.get("subcategoria") and row.get("subcategoria").casefold() == subcategory.casefold():
            score += 4
            reasons.append("mesma subcategoria")
        if device_id and int(row.get("dispositivo_id") or 0) == int(device_id):
            score += 9
            reasons.append("mesmo equipamento")
        elif selected_device_type and row.get("dispositivo_tipo") == selected_device_type:
            score += 3
            reasons.append("mesmo tipo de equipamento")
        if common:
            reasons.append("termos: " + ", ".join(sorted(common)[:5]))
        if score >= 3:
            item = chamado_public_row(row)
            item["similarityScore"] = round(score, 1)
            item["similarityReasons"] = reasons
            scored.append(item)
    scored.sort(key=lambda item: (item["similarityScore"], item["updatedAt"]), reverse=True)

    doc_sql = """
        SELECT doc.*, dispositivo.nome AS dispositivo_nome, criador.nome AS criado_por_nome
        FROM chamados_documentos doc
        LEFT JOIN tecnologia_dispositivos dispositivo ON dispositivo.id=doc.dispositivo_id
        LEFT JOIN usuarios criador ON criador.id=doc.criado_por_id
        WHERE doc.chamado_id IS NULL
        ORDER BY doc.created_at DESC LIMIT 250
    """
    cur.execute(doc_sql)
    documents = []
    for row in cur.fetchall():
        doc_tokens = chamado_tokenize(row.get("titulo"), row.get("descricao"), row.get("categoria"))
        common = query_tokens & doc_tokens
        score = len(common) * 2
        if category and row.get("categoria") in {category, "GERAL"}:
            score += 4 if row.get("categoria") == category else 1
        if device_id and int(row.get("dispositivo_id") or 0) == int(device_id):
            score += 7
        if score >= 2:
            item = chamado_public_document(row)
            item["similarityScore"] = score
            documents.append(item)
    cur.close()
    conn.close()
    documents.sort(key=lambda item: -item["similarityScore"])
    return {"tickets": scored[:6], "documents": documents[:6]}


@app.route("/apps/chamados/api/bootstrap")
@login_required
def chamados_bootstrap_api():
    usuario = current_user_or_logout()
    start_chamados_agenda_scheduler(force=True)
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    users_sql = "SELECT id, nome, login, perfil FROM usuarios WHERE ativo=1"
    user_params = []
    if configured_client_id() != "rio-branco":
        placeholders = ",".join(["%s"] * len(RIO_BRANCO_SEED_USER_LOGINS))
        users_sql += f" AND (login NOT IN ({placeholders}) OR id=%s)"
        user_params.extend(RIO_BRANCO_SEED_USER_LOGINS)
        user_params.append(int(usuario["id"]))
    users_sql += " ORDER BY nome, login"
    cur.execute(users_sql, tuple(user_params))
    users = [public_user(row) for row in cur.fetchall()]
    devices_sql = "SELECT id, nome, tipo, host, localizacao FROM tecnologia_dispositivos WHERE ativo=1"
    device_params = []
    if configured_client_id() != "rio-branco":
        placeholders = ",".join(["%s"] * len(RIO_BRANCO_SEED_DEVICE_HOSTS))
        devices_sql += f" AND host NOT IN ({placeholders})"
        device_params.extend(RIO_BRANCO_SEED_DEVICE_HOSTS)
    devices_sql += " ORDER BY tipo, nome"
    cur.execute(devices_sql, tuple(device_params))
    devices = [{
        "id": int(row["id"]), "name": row.get("nome") or "", "type": row.get("tipo") or "",
        "host": row.get("host") or "", "location": row.get("localizacao") or "",
    } for row in cur.fetchall()]
    cur.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(status NOT IN ('RESOLVIDO','FECHADO','CANCELADO')) AS abertos,
               SUM(status='EM_ATENDIMENTO') AS em_atendimento,
               SUM(status IN ('RESOLVIDO','FECHADO')) AS resolvidos,
               COALESCE(SUM((SELECT COALESCE(SUM(i.minutos_gastos),0) FROM chamados_intervencoes i WHERE i.chamado_id=chamados.id)),0) AS minutos
        FROM chamados
        """
    )
    summary = cur.fetchone() or {}
    cur.close()
    conn.close()
    return jsonify({
        "currentUser": usuario,
        "users": users,
        "devices": devices,
        "categories": list(CHAMADO_CATEGORIAS),
        "priorities": list(CHAMADO_PRIORIDADES),
        "statuses": list(CHAMADO_STATUS),
        "interventionTypes": list(CHAMADO_INTERVENCAO_TIPOS),
        "summary": {
            "total": int(summary.get("total") or 0),
            "open": int(summary.get("abertos") or 0),
            "inProgress": int(summary.get("em_atendimento") or 0),
            "resolved": int(summary.get("resolvidos") or 0),
            "minutesSpent": int(summary.get("minutos") or 0),
        },
    })


def chamado_agenda_payload(payload, current=None):
    current = current or {}
    title = chamado_text(payload.get("title", current.get("titulo")), 180)
    if not title:
        raise ValueError("informe o titulo da tarefa")
    task_type = chamado_choice(
        payload.get("type"), CHAMADO_AGENDA_TIPOS, "tipo de tarefa", current.get("tipo") or "TAREFA"
    )
    status = chamado_choice(
        payload.get("status"), CHAMADO_AGENDA_STATUS, "status da tarefa", current.get("status") or "PENDENTE"
    )
    scheduled_value = payload.get("scheduledAt", current.get("agendado_em"))
    scheduled_at = chamado_datetime_utc(scheduled_value, "a data e hora da tarefa")
    notify_value = payload.get("notifyAt")
    if notify_value in (None, ""):
        if current.get("avisar_em") is not None and "reminderMinutes" not in payload:
            notify_at = chamado_datetime_utc(current["avisar_em"], "a data do aviso")
        else:
            try:
                reminder_minutes = int(payload.get("reminderMinutes", 60))
            except (TypeError, ValueError) as exc:
                raise ValueError("antecedencia do aviso invalida") from exc
            if reminder_minutes < 0 or reminder_minutes > 525600:
                raise ValueError("antecedencia do aviso deve ficar entre 0 e 525600 minutos")
            notify_at = scheduled_at - dt.timedelta(minutes=reminder_minutes)
    else:
        notify_at = chamado_datetime_utc(notify_value, "a data do aviso")
    if notify_at > scheduled_at:
        raise ValueError("o aviso não pode ocorrer depois da tarefa")
    recipients = chamado_email_recipients(payload.get("recipients", current.get("destinatarios")))
    return {
        "ticket_id": chamado_optional_int(payload.get("ticketId", current.get("chamado_id"))),
        "type": task_type,
        "title": title,
        "description": chamado_text(payload.get("description", current.get("descricao")), 12000),
        "scheduled_at": scheduled_at,
        "notify_at": notify_at,
        "recipients": ",".join(recipients),
        "status": status,
    }


@app.route("/apps/chamados/api/agenda", methods=["GET", "POST"])
@login_required
def chamados_agenda_api():
    usuario = current_user_or_logout()
    start_chamados_agenda_scheduler(force=True)
    if request.method == "GET":
        status_filter = chamado_text(request.args.get("status"), 24).upper()
        if status_filter and status_filter not in CHAMADO_AGENDA_STATUS:
            return jsonify({"erro": "status da tarefa invalido"}), 400
        conn = get_conn()
        cur = conn.cursor(dictionary=True)
        sql = CHAMADO_AGENDA_SELECT + " WHERE 1=1"
        params = []
        if status_filter:
            sql += " AND agenda.status=%s"
            params.append(status_filter)
        sql += " ORDER BY (agenda.status='PENDENTE') DESC, agenda.agendado_em, agenda.id LIMIT 500"
        cur.execute(sql, tuple(params))
        items = [chamado_public_agenda(row) for row in cur.fetchall()]
        cur.close()
        conn.close()
        return jsonify({"items": items})

    payload = request.get_json(silent=True) or {}
    try:
        item = chamado_agenda_payload(payload)
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO chamados_agenda
                (chamado_id, criado_por_id, tipo, titulo, descricao,
                 agendado_em, avisar_em, destinatarios, status)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                item["ticket_id"], int(usuario["id"]), item["type"], item["title"],
                item["description"], item["scheduled_at"], item["notify_at"],
                item["recipients"], item["status"],
            ),
        )
        agenda_id = int(cur.lastrowid)
        conn.commit()
    except mysql.connector.IntegrityError:
        conn.rollback()
        return jsonify({"erro": "o chamado relacionado não foi encontrado"}), 400
    finally:
        cur.close()
        conn.close()
    return jsonify({"item": chamado_public_agenda(get_chamado_agenda_item(agenda_id))}), 201


@app.route("/apps/chamados/api/agenda/<int:agenda_id>", methods=["PUT"])
@login_required
def chamados_agenda_update_api(agenda_id):
    current = get_chamado_agenda_item(agenda_id)
    if not current:
        return jsonify({"erro": "tarefa agendada não encontrada"}), 404
    payload = request.get_json(silent=True) or {}
    try:
        item = chamado_agenda_payload(payload, current=current)
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400
    notification_changed = any((
        item["title"] != (current.get("titulo") or ""),
        item["description"] != (current.get("descricao") or ""),
        item["scheduled_at"] != current.get("agendado_em"),
        item["notify_at"] != current.get("avisar_em"),
        item["recipients"] != (current.get("destinatarios") or ""),
        item["status"] == "PENDENTE" and current.get("status") != "PENDENTE",
    ))
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            UPDATE chamados_agenda
            SET chamado_id=%s, tipo=%s, titulo=%s, descricao=%s,
                agendado_em=%s, avisar_em=%s, destinatarios=%s, status=%s,
                email_enviado_em=IF(%s, NULL, email_enviado_em),
                ultima_tentativa_em=IF(%s, NULL, ultima_tentativa_em),
                tentativas=IF(%s, 0, tentativas),
                ultimo_erro=IF(%s, '', ultimo_erro)
            WHERE id=%s
            """,
            (
                item["ticket_id"], item["type"], item["title"], item["description"],
                item["scheduled_at"], item["notify_at"], item["recipients"], item["status"],
                notification_changed, notification_changed, notification_changed,
                notification_changed, agenda_id,
            ),
        )
        conn.commit()
    except mysql.connector.IntegrityError:
        conn.rollback()
        return jsonify({"erro": "o chamado relacionado não foi encontrado"}), 400
    finally:
        cur.close()
        conn.close()
    return jsonify({"item": chamado_public_agenda(get_chamado_agenda_item(agenda_id))})


@app.get("/apps/chamados/api/services-report/options")
@login_required
def chamados_report_options_api():
    with get_conn() as conn, conn.cursor(dictionary=True) as cur:
        cur.execute("SELECT id, protocolo, titulo FROM chamados ORDER BY id DESC")
        return jsonify({"tickets": cur.fetchall()})


@app.get("/apps/chamados/api/services-report/<any(pdf,xlsx):file_format>")
@login_required
def chamados_services_report_api(file_format):
    from apps.chamados.source.services_report import build_report

    try:
        ticket_id = chamado_optional_int(request.args["ticketId"]) if "ticketId" in request.args else None
        if "ticketId" in request.args and not ticket_id:
            raise ValueError()
    except ValueError:
        return jsonify({"erro": "Informe um chamado válido."}), 400

    where = " WHERE c.id=%s" if ticket_id else ""
    params = (ticket_id,) if ticket_id else ()
    with get_conn() as conn, conn.cursor(dictionary=True) as cur:
        cur.execute(CHAMADO_SELECT + where + " ORDER BY c.id DESC", params)
        tickets = [chamado_public_row(row) for row in cur.fetchall()]
        if ticket_id and not tickets:
            return jsonify({"erro": "Chamado não encontrado."}), 404
        cur.execute(
            """
            SELECT i.*, u.nome AS autor_nome
            FROM chamados_intervencoes i
            JOIN chamados c ON c.id=i.chamado_id
            LEFT JOIN usuarios u ON u.id=i.autor_id
            """ + where + " ORDER BY c.id DESC, i.created_at, i.id",
            params,
        )
        interventions = {}
        for row in cur.fetchall():
            interventions.setdefault(row["chamado_id"], []).append(chamado_public_intervention(row))

    output = build_report(file_format, tickets, interventions)
    suffix = f"-chamado-{ticket_id}" if ticket_id else ""
    mime = {
        "pdf": "application/pdf",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    response = send_file(output, mimetype=mime[file_format], as_attachment=True,
                         download_name=f"servicos-prestados{suffix}.{file_format}")
    response.cache_control.no_store = True
    return response


@app.route("/apps/chamados/api/tickets", methods=["GET", "POST"])
@login_required
def chamados_tickets_api():
    usuario = current_user_or_logout()
    if request.method == "GET":
        status_filter = chamado_text(request.args.get("status"), 24).upper()
        category_filter = chamado_text(request.args.get("category"), 40).upper()
        search = chamado_text(request.args.get("search"), 180)
        device_id = chamado_optional_int(request.args.get("deviceId"))
        conn = get_conn()
        cur = conn.cursor(dictionary=True)
        sql = CHAMADO_SELECT + " WHERE 1=1"
        params = []
        if status_filter:
            sql += " AND c.status=%s"
            params.append(status_filter)
        if category_filter:
            sql += " AND c.categoria=%s"
            params.append(category_filter)
        if device_id:
            sql += " AND c.dispositivo_id=%s"
            params.append(device_id)
        if search:
            like = f"%{search}%"
            sql += " AND (c.protocolo LIKE %s OR c.titulo LIKE %s OR c.descricao LIKE %s OR c.sintomas LIKE %s OR c.solucao_resumo LIKE %s)"
            params.extend([like] * 5)
        sql += " ORDER BY FIELD(c.prioridade,'CRITICA','ALTA','MEDIA','BAIXA'), c.updated_at DESC LIMIT 500"
        cur.execute(sql, tuple(params))
        rows = [chamado_public_row(row) for row in cur.fetchall()]
        cur.close()
        conn.close()
        return jsonify({"tickets": rows})

    payload = request.get_json(silent=True) or {}
    try:
        title = chamado_text(payload.get("title"), 180)
        description = chamado_text(payload.get("description"), 12000)
        if not title or not description:
            raise ValueError("informe titulo e descricao do chamado")
        category = chamado_choice(payload.get("category"), CHAMADO_CATEGORIAS, "categoria", "TI")
        priority = chamado_choice(payload.get("priority"), CHAMADO_PRIORIDADES, "prioridade", "MEDIA")
        requester_id = chamado_optional_int(payload.get("requesterId")) or int(usuario["id"])
        assignee_id = chamado_optional_int(payload.get("assigneeId"))
        device_id = chamado_optional_int(payload.get("deviceId"))
        subcategory = chamado_text(payload.get("subcategory"), 100)
        location = chamado_text(payload.get("location"), 160)
        symptoms = chamado_text(payload.get("symptoms"), 12000)
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400

    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    try:
        temporary = "TMP-" + hashlib.sha256(os.urandom(24)).hexdigest()[:20]
        cur.execute(
            """
            INSERT INTO chamados
                (protocolo, titulo, descricao, categoria, subcategoria, prioridade,
                 status, localizacao, sintomas, solicitante_id, responsavel_id,
                 dispositivo_id, criado_por_id)
            VALUES (%s,%s,%s,%s,%s,%s,'ABERTO',%s,%s,%s,%s,%s,%s)
            """,
            (
                temporary, title, description, category, subcategory, priority,
                location, symptoms, requester_id, assignee_id, device_id, int(usuario["id"]),
            ),
        )
        chamado_id = int(cur.lastrowid)
        protocol = f"CH-{dt.datetime.now(dt.UTC).year}-{chamado_id:06d}"
        cur.execute("UPDATE chamados SET protocolo=%s WHERE id=%s", (protocol, chamado_id))
        cur.execute(
            """
            INSERT INTO chamados_intervencoes
                (chamado_id, autor_id, tipo, descricao, status_novo)
            VALUES (%s,%s,'STATUS','Chamado aberto.','ABERTO')
            """,
            (chamado_id, int(usuario["id"])),
        )
        conn.commit()
    except mysql.connector.IntegrityError:
        conn.rollback()
        return jsonify({"erro": "usuario ou equipamento vinculado nao foi encontrado"}), 400
    finally:
        cur.close()
        conn.close()
    return jsonify({"ticket": chamado_public_row(get_chamado(chamado_id))}), 201


@app.route("/apps/chamados/api/tickets/<int:chamado_id>", methods=["GET", "PUT"])
@login_required
def chamados_ticket_api(chamado_id):
    usuario = current_user_or_logout()
    current = get_chamado(chamado_id)
    if not current:
        return jsonify({"erro": "chamado nao encontrado"}), 404
    if request.method == "GET":
        conn = get_conn()
        cur = conn.cursor(dictionary=True)
        cur.execute(
            """
            SELECT i.*, u.nome AS autor_nome
            FROM chamados_intervencoes i
            LEFT JOIN usuarios u ON u.id=i.autor_id
            WHERE i.chamado_id=%s ORDER BY i.created_at, i.id
            """,
            (chamado_id,),
        )
        interventions = [chamado_public_intervention(row) for row in cur.fetchall()]
        cur.execute(
            """
            SELECT doc.*, dispositivo.nome AS dispositivo_nome, criador.nome AS criado_por_nome
            FROM chamados_documentos doc
            LEFT JOIN tecnologia_dispositivos dispositivo ON dispositivo.id=doc.dispositivo_id
            LEFT JOIN usuarios criador ON criador.id=doc.criado_por_id
            WHERE doc.chamado_id=%s ORDER BY doc.created_at DESC
            """,
            (chamado_id,),
        )
        documents = [chamado_public_document(row) for row in cur.fetchall()]
        cur.close()
        conn.close()
        suggestions = chamado_similar_suggestions(
            current.get("titulo", "") + " " + current.get("descricao", "") + " " + (current.get("sintomas") or ""),
            current.get("categoria") or "", current.get("subcategoria") or "",
            current.get("dispositivo_id"), exclude_id=chamado_id,
        )
        return jsonify({
            "ticket": chamado_public_row(current),
            "interventions": interventions,
            "documents": documents,
            "suggestions": suggestions,
        })

    payload = request.get_json(silent=True) or {}
    try:
        title = chamado_text(payload.get("title", current.get("titulo")), 180)
        description = chamado_text(payload.get("description", current.get("descricao")), 12000)
        if not title or not description:
            raise ValueError("informe titulo e descricao do chamado")
        category = chamado_choice(payload.get("category"), CHAMADO_CATEGORIAS, "categoria", current.get("categoria"))
        priority = chamado_choice(payload.get("priority"), CHAMADO_PRIORIDADES, "prioridade", current.get("prioridade"))
        status = chamado_choice(payload.get("status"), CHAMADO_STATUS, "status", current.get("status"))
        requester_id = chamado_optional_int(payload.get("requesterId", current.get("solicitante_id")))
        assignee_id = chamado_optional_int(payload.get("assigneeId", current.get("responsavel_id")))
        device_id = chamado_optional_int(payload.get("deviceId", current.get("dispositivo_id")))
        subcategory = chamado_text(payload.get("subcategory", current.get("subcategoria")), 100)
        location = chamado_text(payload.get("location", current.get("localizacao")), 160)
        symptoms = chamado_text(payload.get("symptoms", current.get("sintomas")), 12000)
        root_cause = chamado_text(payload.get("rootCause", current.get("causa_raiz")), 12000)
        resolution = chamado_text(payload.get("resolution", current.get("solucao_resumo")), 16000)
        if status in {"RESOLVIDO", "FECHADO"} and not resolution:
            raise ValueError("registre a medida resolutiva antes de concluir o chamado")
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400

    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            UPDATE chamados
            SET titulo=%s, descricao=%s, categoria=%s, subcategoria=%s,
                prioridade=%s, status=%s, localizacao=%s, sintomas=%s,
                causa_raiz=%s, solucao_resumo=%s, solicitante_id=%s,
                responsavel_id=%s, dispositivo_id=%s,
                encerrado_em=CASE
                    WHEN %s IN ('RESOLVIDO','FECHADO') AND encerrado_em IS NULL THEN UTC_TIMESTAMP()
                    WHEN %s NOT IN ('RESOLVIDO','FECHADO') THEN NULL
                    ELSE encerrado_em END
            WHERE id=%s
            """,
            (
                title, description, category, subcategory, priority, status, location,
                symptoms, root_cause, resolution, requester_id, assignee_id, device_id,
                status, status, chamado_id,
            ),
        )
        changes = []
        if status != current.get("status"):
            changes.append(f"Status alterado de {current.get('status')} para {status}.")
        if assignee_id != current.get("responsavel_id"):
            changes.append("Responsavel alterado.")
        if priority != current.get("prioridade"):
            changes.append(f"Prioridade alterada para {priority}.")
        if resolution and resolution != (current.get("solucao_resumo") or ""):
            changes.append("Medida resolutiva atualizada.")
        if not changes:
            changes.append("Dados do chamado atualizados.")
        cur.execute(
            """
            INSERT INTO chamados_intervencoes
                (chamado_id, autor_id, tipo, descricao, status_anterior, status_novo, solucao_aplicada)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                chamado_id, int(usuario["id"]), "STATUS" if status != current.get("status") else "COMENTARIO",
                " ".join(changes), current.get("status"), status,
                resolution if resolution != (current.get("solucao_resumo") or "") else "",
            ),
        )
        conn.commit()
    except mysql.connector.IntegrityError:
        conn.rollback()
        return jsonify({"erro": "usuario ou equipamento vinculado nao foi encontrado"}), 400
    finally:
        cur.close()
        conn.close()
    return jsonify({"ticket": chamado_public_row(get_chamado(chamado_id))})


@app.route("/apps/chamados/api/tickets/<int:chamado_id>/interventions", methods=["POST"])
@login_required
def chamados_intervention_api(chamado_id):
    usuario = current_user_or_logout()
    current = get_chamado(chamado_id)
    if not current:
        return jsonify({"erro": "chamado nao encontrado"}), 404
    payload = request.get_json(silent=True) or {}
    try:
        intervention_type = chamado_choice(
            payload.get("type"), CHAMADO_INTERVENCAO_TIPOS, "tipo de registro", "COMENTARIO"
        )
        description = chamado_text(payload.get("description"), 16000)
        resolution = chamado_text(payload.get("resolution"), 16000)
        if not description and not resolution:
            raise ValueError("descreva o trabalho, diagnostico ou solucao")
        minutes = int(payload.get("minutesSpent") or 0)
        if minutes < 0 or minutes > 10080:
            raise ValueError("tempo gasto deve ficar entre 0 e 10080 minutos")
        new_status = chamado_choice(
            payload.get("newStatus"), CHAMADO_STATUS, "status", current.get("status")
        )
        final_resolution = resolution or (current.get("solucao_resumo") or "")
        if new_status in {"RESOLVIDO", "FECHADO"} and not final_resolution:
            raise ValueError("registre a medida resolutiva antes de concluir o chamado")
    except (TypeError, ValueError) as exc:
        return jsonify({"erro": str(exc)}), 400

    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO chamados_intervencoes
                (chamado_id, autor_id, tipo, descricao, minutos_gastos,
                 status_anterior, status_novo, solucao_aplicada)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                chamado_id, int(usuario["id"]), intervention_type,
                description or "Medida resolutiva registrada.", minutes,
                current.get("status"), new_status, resolution,
            ),
        )
        cur.execute(
            """
            UPDATE chamados
            SET status=%s,
                solucao_resumo=CASE WHEN %s<>'' THEN %s ELSE solucao_resumo END,
                responsavel_id=COALESCE(responsavel_id, %s),
                encerrado_em=CASE
                    WHEN %s IN ('RESOLVIDO','FECHADO') AND encerrado_em IS NULL THEN UTC_TIMESTAMP()
                    WHEN %s NOT IN ('RESOLVIDO','FECHADO') THEN NULL
                    ELSE encerrado_em END
            WHERE id=%s
            """,
            (new_status, resolution, resolution, int(usuario["id"]), new_status, new_status, chamado_id),
        )
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return jsonify({"ticket": chamado_public_row(get_chamado(chamado_id))}), 201


@app.route(
    "/apps/chamados/api/tickets/<int:chamado_id>/interventions/<int:intervencao_id>",
    methods=["PUT"],
)
@login_required
def chamados_intervention_update_api(chamado_id, intervencao_id):
    current = get_chamado(chamado_id)
    if not current:
        return jsonify({"erro": "chamado nao encontrado"}), 404

    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT * FROM chamados_intervencoes WHERE id=%s AND chamado_id=%s",
        (intervencao_id, chamado_id),
    )
    intervention = cur.fetchone()
    if not intervention:
        cur.close()
        conn.close()
        return jsonify({"erro": "registro do historico nao encontrado"}), 404

    payload = request.get_json(silent=True) or {}
    try:
        intervention_type = chamado_choice(
            payload.get("type"), CHAMADO_INTERVENCAO_TIPOS, "tipo de registro", intervention.get("tipo")
        )
        description = chamado_text(payload.get("description", intervention.get("descricao")), 16000)
        resolution = chamado_text(payload.get("resolution", intervention.get("solucao_aplicada")), 16000)
        if not description and not resolution:
            raise ValueError("descreva o trabalho, diagnostico ou solucao")
        minutes = int(payload.get("minutesSpent", intervention.get("minutos_gastos")) or 0)
        if minutes < 0 or minutes > 10080:
            raise ValueError("tempo gasto deve ficar entre 0 e 10080 minutos")
    except (TypeError, ValueError) as exc:
        cur.close()
        conn.close()
        return jsonify({"erro": str(exc)}), 400

    old_resolution = chamado_text(intervention.get("solucao_aplicada"))
    try:
        cur.execute(
            """
            UPDATE chamados_intervencoes
            SET tipo=%s, descricao=%s, minutos_gastos=%s, solucao_aplicada=%s
            WHERE id=%s AND chamado_id=%s
            """,
            (intervention_type, description or "Medida resolutiva registrada.", minutes,
             resolution, intervencao_id, chamado_id),
        )
        if old_resolution or resolution:
            cur.execute(
                """
                SELECT solucao_aplicada
                FROM chamados_intervencoes
                WHERE chamado_id=%s AND COALESCE(TRIM(solucao_aplicada), '')<>''
                ORDER BY created_at DESC, id DESC LIMIT 1
                """,
                (chamado_id,),
            )
            latest_resolution = cur.fetchone()
            if latest_resolution:
                cur.execute(
                    "UPDATE chamados SET solucao_resumo=%s WHERE id=%s",
                    (latest_resolution.get("solucao_aplicada") or "", chamado_id),
                )
            elif old_resolution == (current.get("solucao_resumo") or ""):
                cur.execute("UPDATE chamados SET solucao_resumo=NULL WHERE id=%s", (chamado_id,))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return jsonify({"ticket": chamado_public_row(get_chamado(chamado_id))})


@app.route("/apps/chamados/api/similar")
@login_required
def chamados_similar_api():
    try:
        text = chamado_text(request.args.get("text"), 12000)
        category = chamado_text(request.args.get("category"), 40).upper()
        subcategory = chamado_text(request.args.get("subcategory"), 100)
        device_id = chamado_optional_int(request.args.get("deviceId"))
        exclude_id = chamado_optional_int(request.args.get("excludeId"))
        browse_history = str(request.args.get("history") or "").strip().lower() in {"1", "true", "yes"}
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400
    return jsonify(chamado_similar_suggestions(
        text, category, subcategory, device_id, exclude_id, browse_history=browse_history,
    ))


@app.route("/apps/chamados/api/documents", methods=["GET", "POST"])
@login_required
def chamados_documents_api():
    usuario = current_user_or_logout()
    if request.method == "GET":
        try:
            ticket_id = chamado_optional_int(request.args.get("ticketId"))
            device_id = chamado_optional_int(request.args.get("deviceId"))
        except ValueError as exc:
            return jsonify({"erro": str(exc)}), 400
        category = chamado_text(request.args.get("category"), 40).upper()
        search = chamado_text(request.args.get("search"), 180)
        conn = get_conn()
        cur = conn.cursor(dictionary=True)
        sql = """
            SELECT doc.*, dispositivo.nome AS dispositivo_nome, criador.nome AS criado_por_nome
            FROM chamados_documentos doc
            LEFT JOIN tecnologia_dispositivos dispositivo ON dispositivo.id=doc.dispositivo_id
            LEFT JOIN usuarios criador ON criador.id=doc.criado_por_id
            WHERE 1=1
        """
        params = []
        if ticket_id:
            sql += " AND doc.chamado_id=%s"
            params.append(ticket_id)
        else:
            sql += " AND doc.chamado_id IS NULL"
        if device_id:
            sql += " AND doc.dispositivo_id=%s"
            params.append(device_id)
        if category:
            sql += " AND doc.categoria=%s"
            params.append(category)
        if search:
            like = f"%{search}%"
            sql += " AND (doc.titulo LIKE %s OR doc.descricao LIKE %s OR doc.nome_arquivo LIKE %s)"
            params.extend([like, like, like])
        sql += " ORDER BY doc.created_at DESC LIMIT 500"
        cur.execute(sql, tuple(params))
        documents = [chamado_public_document(row) for row in cur.fetchall()]
        cur.close()
        conn.close()
        return jsonify({"documents": documents})

    if request.content_length and request.content_length > CHAMADO_MAX_DOCUMENT_BYTES + 1024 * 1024:
        return jsonify({"erro": "o envio excede o limite de 15 MB"}), 413
    try:
        ticket_id = chamado_optional_int(request.form.get("ticketId"))
        device_id = chamado_optional_int(request.form.get("deviceId"))
        category = chamado_text(request.form.get("category") or "GERAL", 40).upper()
        title = chamado_text(request.form.get("title"), 180)
        description = chamado_text(request.form.get("description"), 12000)
        external_url = chamado_text(request.form.get("externalUrl"), 1000)
        if external_url and urllib.parse.urlparse(external_url).scheme not in {"http", "https"}:
            raise ValueError("o link do documento deve usar HTTP ou HTTPS")
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400

    upload = request.files.get("file")
    stored_name = ""
    original_name = ""
    mime_type = ""
    size = 0
    if upload and upload.filename:
        original_name = secure_filename(upload.filename)
        suffix = Path(original_name).suffix.lower()
        if suffix not in CHAMADO_DOCUMENT_EXTENSIONS:
            return jsonify({"erro": "tipo de arquivo nao permitido"}), 400
        upload.stream.seek(0, os.SEEK_END)
        size = upload.stream.tell()
        upload.stream.seek(0)
        if size > CHAMADO_MAX_DOCUMENT_BYTES:
            return jsonify({"erro": "o arquivo excede o limite de 15 MB"}), 413
        stored_name = hashlib.sha256(os.urandom(32)).hexdigest()[:20] + suffix
        CHAMADOS_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        upload.save(CHAMADOS_UPLOAD_DIR / stored_name)
        mime_type = upload.mimetype or mimetypes.guess_type(original_name)[0] or "application/octet-stream"
    if not stored_name and not external_url:
        return jsonify({"erro": "anexe um arquivo ou informe um link"}), 400
    if not title:
        title = original_name or external_url

    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO chamados_documentos
                (chamado_id, dispositivo_id, criado_por_id, categoria, titulo,
                 descricao, nome_arquivo, arquivo_armazenado, mime_type,
                 tamanho_bytes, url_externa)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                ticket_id, device_id, int(usuario["id"]), category, title,
                description, original_name, stored_name, mime_type, size, external_url,
            ),
        )
        document_id = int(cur.lastrowid)
        conn.commit()
    except Exception:
        conn.rollback()
        if stored_name:
            try:
                (CHAMADOS_UPLOAD_DIR / stored_name).unlink(missing_ok=True)
            except OSError:
                pass
        raise
    finally:
        cur.close()
        conn.close()
    return jsonify({"ok": True, "documentId": document_id}), 201


@app.route("/apps/chamados/api/documents/<int:document_id>", methods=["PUT"])
@login_required
def chamados_document_update_api(document_id):
    if request.content_length and request.content_length > CHAMADO_MAX_DOCUMENT_BYTES + 1024 * 1024:
        return jsonify({"erro": "o envio excede o limite de 15 MB"}), 413

    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM chamados_documentos WHERE id=%s", (document_id,))
    current = cur.fetchone()
    if not current:
        cur.close()
        conn.close()
        return jsonify({"erro": "documento nao encontrado"}), 404

    try:
        device_value = request.form.get("deviceId") if "deviceId" in request.form else current.get("dispositivo_id")
        device_id = chamado_optional_int(device_value)
        category = chamado_text(request.form.get("category", current.get("categoria") or "GERAL"), 40).upper()
        title = chamado_text(request.form.get("title", current.get("titulo")), 180)
        description = chamado_text(request.form.get("description", current.get("descricao")), 12000)
        external_url = chamado_text(request.form.get("externalUrl", current.get("url_externa")), 1000)
        if external_url and urllib.parse.urlparse(external_url).scheme not in {"http", "https"}:
            raise ValueError("o link do documento deve usar HTTP ou HTTPS")
        if not title:
            raise ValueError("informe o titulo do documento")
    except ValueError as exc:
        cur.close()
        conn.close()
        return jsonify({"erro": str(exc)}), 400

    stored_name = current.get("arquivo_armazenado") or ""
    original_name = current.get("nome_arquivo") or ""
    mime_type = current.get("mime_type") or ""
    size = int(current.get("tamanho_bytes") or 0)
    old_stored_name = Path(stored_name).name if stored_name else ""
    new_stored_name = ""
    upload = request.files.get("file")
    if upload and upload.filename:
        original_name = secure_filename(upload.filename)
        suffix = Path(original_name).suffix.lower()
        if suffix not in CHAMADO_DOCUMENT_EXTENSIONS:
            cur.close()
            conn.close()
            return jsonify({"erro": "tipo de arquivo nao permitido"}), 400
        upload.stream.seek(0, os.SEEK_END)
        size = upload.stream.tell()
        upload.stream.seek(0)
        if size > CHAMADO_MAX_DOCUMENT_BYTES:
            cur.close()
            conn.close()
            return jsonify({"erro": "o arquivo excede o limite de 15 MB"}), 413
        new_stored_name = hashlib.sha256(os.urandom(32)).hexdigest()[:20] + suffix
        CHAMADOS_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        upload.save(CHAMADOS_UPLOAD_DIR / new_stored_name)
        stored_name = new_stored_name
        mime_type = upload.mimetype or mimetypes.guess_type(original_name)[0] or "application/octet-stream"
        external_url = ""

    if not stored_name and not external_url:
        cur.close()
        conn.close()
        return jsonify({"erro": "mantenha um arquivo ou informe um link"}), 400

    try:
        cur.execute(
            """
            UPDATE chamados_documentos
            SET dispositivo_id=%s, categoria=%s, titulo=%s, descricao=%s,
                nome_arquivo=%s, arquivo_armazenado=%s, mime_type=%s,
                tamanho_bytes=%s, url_externa=%s
            WHERE id=%s
            """,
            (
                device_id, category, title, description, original_name, stored_name,
                mime_type, size, external_url, document_id,
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        if new_stored_name:
            try:
                (CHAMADOS_UPLOAD_DIR / new_stored_name).unlink(missing_ok=True)
            except OSError:
                pass
        raise
    finally:
        cur.close()
        conn.close()

    if new_stored_name and old_stored_name and old_stored_name != new_stored_name:
        try:
            (CHAMADOS_UPLOAD_DIR / old_stored_name).unlink(missing_ok=True)
        except OSError:
            pass
    return jsonify({"ok": True, "documentId": document_id})


@app.route("/apps/chamados/api/documents/<int:document_id>/download")
@login_required
def chamados_document_download_api(document_id):
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM chamados_documentos WHERE id=%s", (document_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        return jsonify({"erro": "documento nao encontrado"}), 404
    if row.get("url_externa"):
        return redirect(row["url_externa"])
    stored_name = Path(row.get("arquivo_armazenado") or "").name
    if not stored_name or not (CHAMADOS_UPLOAD_DIR / stored_name).is_file():
        return jsonify({"erro": "arquivo nao encontrado no armazenamento"}), 404
    return send_from_directory(
        CHAMADOS_UPLOAD_DIR,
        stored_name,
        as_attachment=True,
        download_name=row.get("nome_arquivo") or stored_name,
    )


@app.route("/apps/chamados")
@login_required
def chamados_static_root():
    return static_app_response("chamados")


@app.route("/apps/chamados/original")
@login_required
def chamados_original_root():
    return integrated_app_redirect("chamados")


@app.route("/apps/chamados/original/<path:subpath>")
@login_required
def chamados_original_static(subpath):
    return integrated_app_redirect("chamados", subpath)


@app.route("/apps/chamados/<path:subpath>")
@login_required
def chamados_static(subpath):
    return static_app_response("chamados", subpath)


# ---------------------------------------------------------------------------
# Tecnologia: monitoramento da rede local
# ---------------------------------------------------------------------------
def technology_json_value(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def technology_json_list(value):
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value:
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except (TypeError, ValueError):
            return []
    return []


def technology_db_timestamp_iso(value):
    """Serializa DATETIME do banco, gravado em UTC, sem perder o fuso na API."""
    if not hasattr(value, "isoformat"):
        return str(value or "")
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.UTC)
    else:
        value = value.astimezone(dt.UTC)
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def technology_utc_cutoff(hours):
    return dt.datetime.now(dt.UTC).replace(tzinfo=None) - dt.timedelta(hours=hours)


TECHNOLOGY_LOCAL_TIMEZONE = ZoneInfo("America/Sao_Paulo")


def technology_network_day_usage(rows, now=None):
    current = now or dt.datetime.now(dt.UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=dt.UTC)
    start = current.astimezone(TECHNOLOGY_LOCAL_TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    totals = {"rxBytes": None, "txBytes": None}
    previous = None
    first = last = None
    omitted = 0
    for row in rows:
        checked = row.get("verificado_em")
        if not isinstance(checked, dt.datetime):
            continue
        checked = checked.replace(tzinfo=dt.UTC) if checked.tzinfo is None else checked
        if not start <= checked <= current:
            continue
        telemetry = technology_json_value(row.get("detalhes")).get("telemetry") or {}
        counters = telemetry.get("counters") or {}
        identity = (telemetry.get("protocol"), counters.get("source"), tuple(sorted(telemetry.get("interfaces") or [])))
        valid = {key: value for key in totals if isinstance(value := counters.get(key), (int, float)) and math.isfinite(value) and value >= 0}
        if previous:
            if not valid:
                omitted += 1
            old_time, old_identity, old_values, old_uptime = previous
            uptime = telemetry.get("uptimeSeconds")
            restarted = isinstance(uptime, (int, float)) and isinstance(old_uptime, (int, float)) and uptime < old_uptime
            elapsed = (checked - old_time).total_seconds()
            compared = False
            for key, value in valid.items():
                old = old_values.get(key)
                if identity == old_identity and not restarted and 0 < elapsed <= 86400 and old is not None and value >= old:
                    totals[key] = (totals[key] or 0) + value - old
                    compared = True
                else:
                    omitted += 1
            if compared:
                first = first or old_time
                last = checked
        previous = (checked, identity, valid, telemetry.get("uptimeSeconds"))
    return {
        "date": start.date().isoformat(), "timezone": "America/Sao_Paulo",
        "downloadBytes": totals["rxBytes"], "uploadBytes": totals["txBytes"],
        "totalBytes": sum(totals.values()) if all(v is not None for v in totals.values()) else None,
        "measuredFrom": technology_db_timestamp_iso(first), "measuredUntil": technology_db_timestamp_iso(last),
        "omittedIntervals": omitted,
    }


def technology_printer_week_start(now=None):
    current = now or dt.datetime.now(dt.UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=dt.UTC)
    local_now = current.astimezone(TECHNOLOGY_LOCAL_TIMEZONE)
    week_start_date = local_now.date() - dt.timedelta(days=(local_now.weekday() + 1) % 7)
    week_start_local = dt.datetime.combine(
        week_start_date, dt.time.min, tzinfo=TECHNOLOGY_LOCAL_TIMEZONE
    )
    return local_now, week_start_local.astimezone(dt.UTC).replace(tzinfo=None)


def technology_printer_page_usage(rows, now=None):
    """Converte o contador acumulado do Printer-MIB em quatro semanas de uso."""
    local_now, _ = technology_printer_week_start(now)
    today = local_now.date()
    week_start = today - dt.timedelta(days=(today.weekday() + 1) % 7)
    history_start = week_start - dt.timedelta(weeks=3)
    dates = [history_start + dt.timedelta(days=offset) for offset in range((today - history_start).days + 1)]
    totals = {day: 0 for day in dates}
    day_labels = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")
    previous_count = None
    comparisons = 0
    current_count = None
    coverage_started_at = None

    for row in rows:
        details = technology_json_value(row.get("detalhes"))
        telemetry = details.get("telemetry") if isinstance(details.get("telemetry"), dict) else {}
        try:
            page_count = int(telemetry.get("pageCount"))
        except (TypeError, ValueError):
            continue
        checked_at = row.get("verificado_em")
        if page_count < 0 or not isinstance(checked_at, dt.datetime):
            continue
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=dt.UTC)
        else:
            checked_at = checked_at.astimezone(dt.UTC)
        checked_date = checked_at.astimezone(TECHNOLOGY_LOCAL_TIMEZONE).date()
        if coverage_started_at is None:
            coverage_started_at = checked_at

        if previous_count is not None and checked_date in totals:
            # Contadores podem reiniciar após manutenção. Nesse intervalo a
            # diferença é desconhecida e nunca deve virar impressão negativa.
            totals[checked_date] += max(0, page_count - previous_count)
            comparisons += 1
        previous_count = page_count
        current_count = page_count

    return {
        "periodStart": week_start.isoformat(),
        "periodEnd": today.isoformat(),
        "historyStart": history_start.isoformat(),
        "todayPages": totals.get(today, 0),
        "weekPages": sum(pages for day, pages in totals.items() if day >= week_start),
        "fourWeekPages": sum(totals.values()),
        "currentCounter": current_count,
        "hasComparisons": comparisons > 0,
        "coverageStartedAt": technology_db_timestamp_iso(coverage_started_at) if coverage_started_at else None,
        "todayComplete": bool(
            coverage_started_at
            and coverage_started_at.astimezone(TECHNOLOGY_LOCAL_TIMEZONE)
            <= dt.datetime.combine(today, dt.time.min, tzinfo=TECHNOLOGY_LOCAL_TIMEZONE)
        ),
        "days": [
            {"date": day.isoformat(), "label": day_labels[day.weekday()], "pages": totals[day]}
            for day in dates if day >= week_start
        ],
        "weeks": [
            {
                "start": start.isoformat(),
                "end": min(today, start + dt.timedelta(days=6)).isoformat(),
                "label": f"{start.strftime('%d/%m')}–{min(today, start + dt.timedelta(days=6)).strftime('%d/%m')}",
                "pages": sum(
                    totals.get(start + dt.timedelta(days=offset), 0)
                    for offset in range(7)
                ),
                "current": start == week_start,
            }
            for start in (history_start + dt.timedelta(weeks=offset) for offset in range(4))
        ],
    }


def technology_link_history_bucket_minutes(hours):
    if hours <= 24:
        return 5
    if hours <= 168:
        return 30
    if hours <= 720:
        return 120
    return 360


def technology_link_usage_history_report(rows, speed_rows, config, hours, bucket_minutes):
    """Monta o relatório histórico a partir das médias agregadas pelo banco."""
    download_capacity = float(config.get("linkDownloadCapacityMbps") or 0)
    upload_capacity = float(config.get("linkUploadCapacityMbps") or 0)

    def percentage(value, capacity):
        return round(float(value or 0) / capacity * 100, 2) if capacity > 0 else None

    devices = {}
    samples = []
    timeline = {}
    for row in rows or []:
        checked_at = row.get("bucket_at")
        download = max(0.0, float(row.get("download_mbps") or 0))
        upload = max(0.0, float(row.get("upload_mbps") or 0))
        download_peak = max(download, float(row.get("download_peak_mbps") or download))
        upload_peak = max(upload, float(row.get("upload_peak_mbps") or upload))
        sample_count = max(1, int(row.get("sample_count") or 1))
        device_id = int(row["device_id"])
        checked_iso = technology_db_timestamp_iso(checked_at)
        sample = {
            "deviceId": device_id,
            "name": row.get("nome") or row.get("host") or "Equipamento",
            "host": row.get("host") or "",
            "checkedAt": checked_iso,
            "downloadMbps": round(download, 3),
            "uploadMbps": round(upload, 3),
            "downloadPct": percentage(download, download_capacity),
            "uploadPct": percentage(upload, upload_capacity),
            "sampleCount": sample_count,
        }
        samples.append(sample)
        summary = devices.setdefault(device_id, {
            "deviceId": device_id,
            "name": sample["name"],
            "host": sample["host"],
            "weightedDownload": 0.0,
            "weightedUpload": 0.0,
            "peakDownloadMbps": 0.0,
            "peakUploadMbps": 0.0,
            "sampleCount": 0,
            "lastMeasuredAt": checked_iso,
        })
        summary["weightedDownload"] += download * sample_count
        summary["weightedUpload"] += upload * sample_count
        summary["peakDownloadMbps"] = max(summary["peakDownloadMbps"], download_peak)
        summary["peakUploadMbps"] = max(summary["peakUploadMbps"], upload_peak)
        summary["sampleCount"] += sample_count
        summary["lastMeasuredAt"] = checked_iso

        point = timeline.setdefault(checked_iso, {
            "checkedAt": checked_iso, "downloadMbps": 0.0, "uploadMbps": 0.0,
            "monitoredDeviceCount": 0,
        })
        point["downloadMbps"] += download
        point["uploadMbps"] += upload
        point["monitoredDeviceCount"] += 1

    device_summaries = []
    for summary in devices.values():
        count = summary.pop("sampleCount")
        weighted_download = summary.pop("weightedDownload")
        weighted_upload = summary.pop("weightedUpload")
        average_download = weighted_download / count if count else 0
        average_upload = weighted_upload / count if count else 0
        summary.update({
            "averageDownloadMbps": round(average_download, 3),
            "averageUploadMbps": round(average_upload, 3),
            "averageDownloadPct": percentage(average_download, download_capacity),
            "averageUploadPct": percentage(average_upload, upload_capacity),
            "peakDownloadMbps": round(summary["peakDownloadMbps"], 3),
            "peakUploadMbps": round(summary["peakUploadMbps"], 3),
            "peakDownloadPct": percentage(summary["peakDownloadMbps"], download_capacity),
            "peakUploadPct": percentage(summary["peakUploadMbps"], upload_capacity),
            "sampleCount": count,
        })
        device_summaries.append(summary)
    device_summaries.sort(
        key=lambda item: max(item.get("peakDownloadPct") or 0, item.get("peakUploadPct") or 0),
        reverse=True,
    )

    speed_by_time = {}
    for row in speed_rows or []:
        checked_iso = technology_db_timestamp_iso(row.get("bucket_at"))
        speed_by_time[checked_iso] = {
            "internetDownloadMbps": round(float(row.get("download_mbps") or 0), 3),
            "internetUploadMbps": round(float(row.get("upload_mbps") or 0), 3),
        }
    timeline_rows = []
    for checked_iso, point in sorted(timeline.items()):
        point["downloadMbps"] = round(point["downloadMbps"], 3)
        point["uploadMbps"] = round(point["uploadMbps"], 3)
        point["downloadPct"] = percentage(point["downloadMbps"], download_capacity)
        point["uploadPct"] = percentage(point["uploadMbps"], upload_capacity)
        point.update(speed_by_time.get(checked_iso, {}))
        timeline_rows.append(point)

    occupancy_values = [
        max(point.get("downloadPct") or 0, point.get("uploadPct") or 0)
        for point in timeline_rows
        if point.get("downloadPct") is not None or point.get("uploadPct") is not None
    ]
    return {
        "hours": hours,
        "bucketMinutes": bucket_minutes,
        "downloadCapacityMbps": download_capacity,
        "uploadCapacityMbps": upload_capacity,
        "capacityConfigured": download_capacity > 0 and upload_capacity > 0,
        "averageUsagePct": round(sum(occupancy_values) / len(occupancy_values), 2) if occupancy_values else None,
        "peakUsagePct": round(max(occupancy_values), 2) if occupancy_values else None,
        "devices": device_summaries,
        "timeline": timeline_rows,
        "samples": samples,
        "exactWanAttribution": False,
    }


def technology_public_metric(row, prefix=""):
    if not row or not row.get(f"{prefix}status"):
        return None
    checked_at = row.get(f"{prefix}verificado_em")
    details = technology_json_value(row.get(f"{prefix}detalhes"))
    telemetry = details.get("telemetry") if isinstance(details.get("telemetry"), dict) else None
    collected_macs = network_mac_addresses((telemetry or {}).get("macAddresses") or [])
    return {
        "status": row.get(f"{prefix}status"),
        "latencyMs": float(row[f"{prefix}latencia_ms"]) if row.get(f"{prefix}latencia_ms") is not None else None,
        "packetLossPct": float(row.get(f"{prefix}perda_pct") or 0),
        "jitterMs": float(row[f"{prefix}jitter_ms"]) if row.get(f"{prefix}jitter_ms") is not None else None,
        "serviceOk": None if row.get(f"{prefix}servico_ok") is None else bool(row.get(f"{prefix}servico_ok")),
        "message": row.get(f"{prefix}mensagem") or "",
        "checkedAt": technology_db_timestamp_iso(checked_at),
        "telemetry": telemetry,
        "macAddresses": collected_macs or network_mac_addresses(details.get("macAddresses") or []),
        "macSource": ((telemetry or {}).get("protocol") or "Coleta") if collected_macs else details.get("macSource") or "",
        "macObservations": details.get("macObservations") if isinstance(details.get("macObservations"), list) else [],
        "addresses": details.get("addresses") if isinstance(details.get("addresses"), list) else [],
        "activeAddress": details.get("activeAddress") or "",
    }


def technology_public_device(row):
    return {
        "id": int(row["id"]),
        "nome": row.get("nome") or "",
        "tipo": row.get("tipo") or "OUTRO",
        "host": row.get("host") or "",
        "networkAddresses": device_network_addresses(row),
        "arduino": is_arduino_device(row),
        "porta": int(row["porta"]) if row.get("porta") is not None else None,
        "sonda": row.get("sonda") or "ICMP",
        "localizacao": row.get("localizacao") or "",
        "observacoes": row.get("observacoes") or "",
        "critico": bool(row.get("critico")),
        "ativo": bool(row.get("ativo")),
        "latenciaAlertaMs": float(row.get("latencia_alerta_ms") or 80),
        "perdaAlertaPct": float(row.get("perda_alerta_pct") or 5),
        "downloadAlertMbps": float(row.get("download_alerta_mbps") or 50),
        "uploadAlertMbps": float(row.get("upload_alerta_mbps") or 10),
        "cpuAlertPct": float(row.get("cpu_alerta_pct") or 90),
        "memoryAlertPct": float(row.get("memoria_alerta_pct") or 90),
        "diskAlertPct": float(row.get("disco_alerta_pct") or 90),
        "trafficAlertMbps": float(row.get("trafego_alerta_mbps") or 100),
        "snmpPort": int(row.get("snmp_port") or 161),
        "hasSnmpCommunity": bool(row.get("snmp_community")),
        "agentPort": int(row["agente_porta"]) if row.get("agente_porta") is not None else None,
        "agentPath": row.get("agente_path") or "/metrics",
        "huaweiCredentialEnvPrefix": huawei_credential_env_prefix(row.get("host")),
        "huaweiCredentialsConfigured": huawei_credentials_configured(row.get("host")),
        "internetInterfaces": technology_json_list(row.get("interfaces_internet")),
        "internalInterfaces": technology_json_list(row.get("interfaces_rede_interna")),
        "availability24h": float(row["disponibilidade_24h"]) if row.get("disponibilidade_24h") is not None else None,
        "avgLatency24h": float(row["latencia_media_24h"]) if row.get("latencia_media_24h") is not None else None,
        "avgLoss24h": float(row["perda_media_24h"]) if row.get("perda_media_24h") is not None else None,
        "checks24h": int(row.get("checagens_24h") or 0),
        "ultimaMetrica": technology_public_metric(row, "ultima_"),
    }


def technology_device_identity_key(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    return re.sub(r"[^A-Z0-9]+", "", text.encode("ascii", "ignore").decode("ascii").upper())


def technology_registered_device_index(rows, exclude_device_id=None):
    by_host = {}
    by_name = {}
    for row in rows:
        if exclude_device_id is not None and int(row.get("id") or 0) == int(exclude_device_id):
            continue
        try:
            addresses = device_network_addresses(row)
        except (TypeError, ValueError):
            addresses = [{"host": str(row.get("host") or "").strip()}]
        for address in addresses:
            if address.get("host"):
                by_host.setdefault(address["host"], row)

        details = technology_json_value(row.get("ultima_detalhes"))
        telemetry = details.get("telemetry") if isinstance(details.get("telemetry"), dict) else {}
        netbios = details.get("netbios") if isinstance(details.get("netbios"), dict) else {}
        identity_names = [row.get("nome"), telemetry.get("systemName"), netbios.get("name")]
        for name in identity_names:
            identity_key = technology_device_identity_key(name)
            if identity_key:
                by_name.setdefault(identity_key, row)
    return {"hosts": by_host, "names": by_name}


def technology_registered_device_hosts(rows):
    return {
        host: row.get("nome") or row.get("host") or "Equipamento"
        for host, row in technology_registered_device_index(rows)["hosts"].items()
    }


def technology_registered_device_match(index, host="", identity_name=""):
    registered = (index.get("hosts") or {}).get(str(host or "").strip())
    if registered:
        return registered
    identity_key = technology_device_identity_key(identity_name)
    return (index.get("names") or {}).get(identity_key) if identity_key else None


def technology_device_address_conflict(device, rows, exclude_device_id=None):
    index = technology_registered_device_index(rows, exclude_device_id=exclude_device_id)
    for address in device_network_addresses(device):
        registered = technology_registered_device_match(index, host=address.get("host"))
        if registered:
            return address.get("host"), registered
    return None


def technology_riob_smtp_config():
    schema = str(os.environ.get("RIOB_DB_NAME") or "riobranco").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]+", schema):
        return None
    try:
        account_id = int(os.environ.get("TECH_ALERT_EMAIL_ACCOUNT_ID") or 0)
    except (TypeError, ValueError):
        account_id = 0
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            f"""
            SELECT id, account_name, email_user, email_pass, smtp_host,
                   smtp_port, smtp_use_tls
            FROM `{schema}`.gestor_email_config
            WHERE COALESCE(enabled, 1)=1
              AND COALESCE(smtp_host, '') <> ''
              AND COALESCE(email_user, '') <> ''
              AND COALESCE(email_pass, '') <> ''
            ORDER BY (id=%s) DESC, id ASC
            LIMIT 1
            """,
            (account_id,),
        )
        row = cur.fetchone()
    except mysql.connector.Error:
        row = None
    finally:
        cur.close()
        conn.close()
    if not row:
        return None
    return {
        "host": str(row.get("smtp_host") or "").strip(),
        "port": int(row.get("smtp_port") or 587),
        "user": str(row.get("email_user") or "").strip(),
        "password": str(row.get("email_pass") or ""),
        "sender": str(row.get("email_user") or "").strip(),
        "useTls": bool(row.get("smtp_use_tls")),
        "source": "riob",
        "accountName": str(row.get("account_name") or f"Conta {row.get('id')}").strip(),
    }


def technology_email_config():
    host = str(os.environ.get("SMTP_HOST") or "").strip()
    user = str(os.environ.get("SMTP_USER") or "").strip()
    password = str(os.environ.get("SMTP_PASSWORD") or "")
    sender = str(os.environ.get("SMTP_FROM") or user).strip()
    recipient = str(os.environ.get("TECH_ALERT_EMAIL_TO") or TECH_ALERT_DEFAULT_TO).strip()
    try:
        port = int(os.environ.get("SMTP_PORT") or 587)
    except (TypeError, ValueError):
        port = 587
    use_tls = str(os.environ.get("SMTP_USE_TLS", "1")).strip().lower() not in {"0", "false", "nao", "não", "off"}
    config = {
        "host": host, "port": port, "user": user, "password": password,
        "sender": sender, "useTls": use_tls, "source": "environment",
        "accountName": "SMTP do ambiente",
    } if host else (technology_riob_smtp_config() or {
        "host": "", "port": port, "user": "", "password": "",
        "sender": "", "useTls": use_tls, "source": "none", "accountName": "",
    })
    config["recipient"] = recipient
    config["configured"] = bool(
        config["host"] and config["sender"] and recipient
        and (not config["user"] or config["password"])
    )
    return config


def send_technology_email(subject, body):
    config = technology_email_config()
    if not config["configured"]:
        raise RuntimeError("SMTP não configurado: informe servidor, remetente e credencial")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = config["sender"]
    message["To"] = config["recipient"]
    message.set_content(body)
    context = ssl.create_default_context()
    if config["port"] == 465:
        client = smtplib.SMTP_SSL(config["host"], config["port"], timeout=15, context=context)
    else:
        client = smtplib.SMTP(config["host"], config["port"], timeout=15)
    with client:
        if config["port"] != 465 and config["useTls"]:
            client.starttls(context=context)
        if config["user"]:
            client.login(config["user"], config["password"])
        client.send_message(message)
    return config["recipient"]


def technology_smtp_error_message(exc):
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        failures = []
        temporary = False
        for recipient, response in (exc.recipients or {}).items():
            code, message = response if isinstance(response, tuple) and len(response) == 2 else (0, response)
            try:
                code = int(code or 0)
            except (TypeError, ValueError):
                code = 0
            temporary = temporary or 400 <= code < 500
            detail = message.decode("utf-8", errors="replace") if isinstance(message, bytes) else str(message or "")
            failures.append(f"{recipient}: {code} {detail}".strip())
        prefix = "O servidor SMTP recusou temporariamente o destinatário" if temporary else "O servidor SMTP recusou o destinatário"
        return f"{prefix}: {'; '.join(failures)}"
    return f"{type(exc).__name__}: {exc}"


def technology_clear_email_errors():
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute("UPDATE tecnologia_alertas_recursos SET ultimo_erro='' WHERE ultimo_erro<>''")
        conn.commit()
    finally:
        cur.close()
        conn.close()


def technology_alert_config_defaults():
    return {
        "notifyInternetDown": True,
        "notifyLinkSlow": True,
        "notifyLinkUsage": False,
        "notifyGateway": True,
        "notifyCpu": True,
        "notifyMemory": True,
        "notifyDisk": True,
        "notifyDeviceNetwork": True,
        "linkUsageThresholdPct": 80.0,
        "linkDownloadCapacityMbps": 0.0,
        "linkUploadCapacityMbps": 0.0,
        "includeConsumers": True,
        "updatedAt": None,
    }


def technology_public_alert_config(row):
    config = technology_alert_config_defaults()
    if not row:
        return config
    config.update({
        "notifyInternetDown": bool(row.get("notificar_internet_queda")),
        "notifyLinkSlow": bool(row.get("notificar_link_lento")),
        "notifyLinkUsage": bool(row.get("notificar_uso_link")),
        "notifyGateway": bool(row.get("notificar_gateway")),
        "notifyCpu": bool(row.get("notificar_cpu")),
        "notifyMemory": bool(row.get("notificar_memoria")),
        "notifyDisk": bool(row.get("notificar_disco")),
        "notifyDeviceNetwork": bool(row.get("notificar_rede_equipamento")),
        "linkUsageThresholdPct": float(row.get("uso_link_limite_pct") or 80),
        "linkDownloadCapacityMbps": float(row.get("capacidade_download_mbps") or 0),
        "linkUploadCapacityMbps": float(row.get("capacidade_upload_mbps") or 0),
        "includeConsumers": bool(row.get("incluir_consumidores")),
        "updatedAt": technology_db_timestamp_iso(row.get("updated_at")),
    })
    return config


def get_technology_alert_config():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM tecnologia_alertas_config WHERE id=1")
        return technology_public_alert_config(cur.fetchone())
    finally:
        cur.close()
        conn.close()


def normalize_technology_alert_config(payload, current=None):
    if not isinstance(payload, dict):
        raise ValueError("a configuração de alertas deve ser um objeto JSON")
    current = dict(current or technology_alert_config_defaults())
    boolean_keys = {
        "notifyInternetDown", "notifyLinkSlow", "notifyLinkUsage", "notifyGateway",
        "notifyCpu", "notifyMemory", "notifyDisk", "notifyDeviceNetwork", "includeConsumers",
    }
    config = dict(current)
    for key in boolean_keys:
        if key in payload:
            raw_value = payload.get(key)
            if isinstance(raw_value, bool):
                config[key] = raw_value
            elif isinstance(raw_value, (int, float)) and raw_value in {0, 1}:
                config[key] = bool(raw_value)
            elif isinstance(raw_value, str) and raw_value.strip().lower() in {"true", "false", "1", "0"}:
                config[key] = raw_value.strip().lower() in {"true", "1"}
            else:
                raise ValueError(f"valor booleano inválido em {key}")

    def numeric(key, minimum, maximum):
        if key not in payload:
            return float(config.get(key) or 0)
        try:
            value = float(payload.get(key))
        except (TypeError, ValueError):
            raise ValueError(f"valor inválido em {key}")
        if value < minimum or value > maximum:
            raise ValueError(f"{key} deve ficar entre {minimum:g} e {maximum:g}")
        return value

    config["linkUsageThresholdPct"] = numeric("linkUsageThresholdPct", 1, 100)
    config["linkDownloadCapacityMbps"] = numeric("linkDownloadCapacityMbps", 0, 1_000_000)
    config["linkUploadCapacityMbps"] = numeric("linkUploadCapacityMbps", 0, 1_000_000)
    if config["notifyLinkUsage"] and (
        config["linkDownloadCapacityMbps"] <= 0 or config["linkUploadCapacityMbps"] <= 0
    ):
        raise ValueError("informe as capacidades contratadas de download e upload para ativar o uso do link")
    return config


def save_technology_alert_config(payload):
    config = normalize_technology_alert_config(payload, get_technology_alert_config())
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            UPDATE tecnologia_alertas_config
            SET notificar_internet_queda=%s, notificar_link_lento=%s,
                notificar_uso_link=%s, notificar_gateway=%s, notificar_cpu=%s,
                notificar_memoria=%s, notificar_disco=%s,
                notificar_rede_equipamento=%s, uso_link_limite_pct=%s,
                capacidade_download_mbps=%s, capacidade_upload_mbps=%s,
                incluir_consumidores=%s
            WHERE id=1
            """,
            (
                int(config["notifyInternetDown"]), int(config["notifyLinkSlow"]),
                int(config["notifyLinkUsage"]), int(config["notifyGateway"]),
                int(config["notifyCpu"]), int(config["notifyMemory"]),
                int(config["notifyDisk"]), int(config["notifyDeviceNetwork"]),
                config["linkUsageThresholdPct"], config["linkDownloadCapacityMbps"],
                config["linkUploadCapacityMbps"], int(config["includeConsumers"]),
            ),
        )
        disabled_resources = [
            resource for resource, key in TECH_ALERT_RESOURCE_CONFIG.items()
            if not config.get(key, True)
        ]
        if disabled_resources:
            placeholders = ",".join(["%s"] * len(disabled_resources))
            cur.execute(
                f"""
                UPDATE tecnologia_alertas_recursos
                SET ativo=0, recuperado_em=NOW(), ultimo_erro=''
                WHERE ativo=1 AND recurso IN ({placeholders})
                """,
                tuple(disabled_resources),
            )
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return get_technology_alert_config()


def technology_link_usage_snapshot(devices, results=None, config=None):
    """Prefer a boundary interface and retain the endpoint sum as attribution estimate."""
    config = config or technology_alert_config_defaults()
    contributors = []
    boundary = {
        "internetDownloadMbps": 0.0, "internetUploadMbps": 0.0,
        "internalDownloadMbps": 0.0, "internalUploadMbps": 0.0,
        "internetInterfaces": [], "internalInterfaces": [],
    }

    def selected_rows(telemetry, configured_names):
        wanted = {str(name).strip().casefold() for name in configured_names or [] if str(name).strip()}
        if not wanted:
            return []
        matched = []
        for row in telemetry.get("interfaceTraffic") or []:
            if not isinstance(row, dict):
                continue
            identities = {
                str(row.get("index") or "").strip().casefold(),
                str(row.get("name") or "").strip().casefold(),
                str(row.get("alias") or "").strip().casefold(),
            }
            if wanted & (identities - {""}):
                matched.append(row)
        return matched

    for index, device in enumerate(devices or []):
        result = results[index] if results is not None and index < len(results) else None
        if result is not None:
            details = result.get("details") if isinstance(result.get("details"), dict) else {}
            telemetry = details.get("telemetry") if isinstance(details.get("telemetry"), dict) else {}
            measured_at = result.get("checkedAt")
        elif "ultimaMetrica" in device:
            metric = device.get("ultimaMetrica") if isinstance(device.get("ultimaMetrica"), dict) else {}
            telemetry = metric.get("telemetry") if isinstance(metric.get("telemetry"), dict) else {}
            measured_at = metric.get("checkedAt")
        else:
            details = technology_json_value(device.get("ultima_detalhes"))
            telemetry = details.get("telemetry") if isinstance(details.get("telemetry"), dict) else {}
            measured_at = technology_db_timestamp_iso(device.get("ultima_verificado_em"))
        internet_names = (
            device.get("internetInterfaces")
            if "internetInterfaces" in device
            else technology_json_list(device.get("interfaces_internet"))
        )
        internal_names = (
            device.get("internalInterfaces")
            if "internalInterfaces" in device
            else technology_json_list(device.get("interfaces_rede_interna"))
        )
        for row in selected_rows(telemetry, internet_names):
            if row.get("rxMbps") is None and row.get("txMbps") is None:
                continue
            rx = max(0.0, float(row.get("rxMbps") or 0))
            tx = max(0.0, float(row.get("txMbps") or 0))
            boundary["internetDownloadMbps"] += rx
            boundary["internetUploadMbps"] += tx
            boundary["internetInterfaces"].append({
                "deviceId": int(device["id"]), "deviceName": device.get("nome") or "Equipamento",
                "name": row.get("name") or row.get("index"), "alias": row.get("alias") or "",
                "downloadMbps": round(rx, 3), "uploadMbps": round(tx, 3), "measuredAt": measured_at,
            })
        for row in selected_rows(telemetry, internal_names):
            if row.get("rxMbps") is None and row.get("txMbps") is None:
                continue
            download = max(0.0, float(row.get("txMbps") or 0))
            upload = max(0.0, float(row.get("rxMbps") or 0))
            boundary["internalDownloadMbps"] += download
            boundary["internalUploadMbps"] += upload
            boundary["internalInterfaces"].append({
                "deviceId": int(device["id"]), "deviceName": device.get("nome") or "Equipamento",
                "name": row.get("name") or row.get("index"), "alias": row.get("alias") or "",
                "downloadMbps": round(download, 3), "uploadMbps": round(upload, 3), "measuredAt": measured_at,
            })
        if str(device.get("tipo") or "").upper() in {"INTERNET", "ROTEADOR"}:
            continue
        try:
            download = max(0.0, float(telemetry.get("downloadMbps") or 0))
            upload = max(0.0, float(telemetry.get("uploadMbps") or 0))
        except (TypeError, ValueError):
            continue
        if telemetry.get("downloadMbps") is None and telemetry.get("uploadMbps") is None:
            continue
        network_pct = telemetry.get("networkPct")
        contributors.append({
            "deviceId": int(device["id"]),
            "name": device.get("nome") or device.get("host") or "Equipamento",
            "host": device.get("host") or "",
            "downloadMbps": round(download, 3),
            "uploadMbps": round(upload, 3),
            "networkPct": round(float(network_pct), 2) if network_pct is not None else None,
            "measuredAt": measured_at,
            "totalMbps": round(download + upload, 3),
        })
    contributors.sort(key=lambda item: item["totalMbps"], reverse=True)
    download_total = sum(item["downloadMbps"] for item in contributors)
    upload_total = sum(item["uploadMbps"] for item in contributors)
    download_capacity = float(config.get("linkDownloadCapacityMbps") or 0)
    upload_capacity = float(config.get("linkUploadCapacityMbps") or 0)
    boundary_available = bool(boundary["internetInterfaces"])
    effective_download = boundary["internetDownloadMbps"] if boundary_available else download_total
    effective_upload = boundary["internetUploadMbps"] if boundary_available else upload_total
    download_pct = (effective_download / download_capacity * 100) if download_capacity > 0 else None
    upload_pct = (effective_upload / upload_capacity * 100) if upload_capacity > 0 else None
    percentages = [("download", download_pct), ("upload", upload_pct)]
    available_percentages = [(direction, value) for direction, value in percentages if value is not None]
    direction, usage_pct = max(available_percentages, key=lambda item: item[1]) if available_percentages else (None, None)
    return {
        "available": bool((boundary_available or contributors) and usage_pct is not None),
        "usagePct": round(usage_pct, 2) if usage_pct is not None else None,
        "direction": direction,
        "downloadMbps": round(effective_download, 3),
        "uploadMbps": round(effective_upload, 3),
        "downloadCapacityMbps": download_capacity,
        "uploadCapacityMbps": upload_capacity,
        "monitoredDeviceCount": len(contributors),
        "contributors": contributors,
        "measurementMode": "boundary" if boundary_available else "monitored-estimate",
        "internetMeasured": boundary_available,
        "internet": {
            "available": boundary_available,
            "downloadMbps": round(boundary["internetDownloadMbps"], 3) if boundary_available else None,
            "uploadMbps": round(boundary["internetUploadMbps"], 3) if boundary_available else None,
            "downloadPct": round(download_pct, 2) if boundary_available and download_pct is not None else None,
            "uploadPct": round(upload_pct, 2) if boundary_available and upload_pct is not None else None,
            "interfaces": boundary["internetInterfaces"],
        },
        "internal": {
            "available": bool(boundary["internalInterfaces"]),
            "downloadMbps": round(boundary["internalDownloadMbps"], 3) if boundary["internalInterfaces"] else None,
            "uploadMbps": round(boundary["internalUploadMbps"], 3) if boundary["internalInterfaces"] else None,
            "additionalDownloadMbps": round(max(0, boundary["internalDownloadMbps"] - boundary["internetDownloadMbps"]), 3)
                if boundary_available and boundary["internalInterfaces"] else None,
            "additionalUploadMbps": round(max(0, boundary["internalUploadMbps"] - boundary["internetUploadMbps"]), 3)
                if boundary_available and boundary["internalInterfaces"] else None,
            "interfaces": boundary["internalInterfaces"],
        },
        "unattributed": {
            "downloadMbps": round(max(0, effective_download - download_total), 3) if boundary_available else None,
            "uploadMbps": round(max(0, effective_upload - upload_total), 3) if boundary_available else None,
            "approximate": True,
        },
        "exactWanAttribution": False,
    }


def technology_apply_link_usage_telemetry(devices, results, config):
    snapshot = technology_link_usage_snapshot(devices, results, config)
    target_index = next(
        (index for index, device in enumerate(devices) if str(device.get("tipo") or "").upper() == "INTERNET"),
        None,
    )
    if target_index is None or not snapshot["available"]:
        return snapshot
    if str(results[target_index].get("status") or "").upper() == "OFFLINE":
        return snapshot
    top = snapshot["contributors"][:5] if config.get("includeConsumers") else []
    top_text = "; ".join(
        f"{item['name']} ({item['host']}): {item['downloadMbps']:.1f} Mbps ↓ / {item['uploadMbps']:.1f} Mbps ↑"
        for item in top
    )
    direction_label = "download" if snapshot["direction"] == "download" else "upload"
    source_label = (
        "uso total medido na interface de Internet"
        if snapshot.get("internetMeasured")
        else "uso estimado dos equipamentos monitorados"
    )
    summary = (
        f"{source_label} em {snapshot['usagePct']:.1f}% no {direction_label}; "
        f"total {snapshot['downloadMbps']:.1f} Mbps ↓ / {snapshot['uploadMbps']:.1f} Mbps ↑"
    )
    alert_description = f"{summary}; maiores consumidores: {top_text}" if top_text else summary
    result = results[target_index]
    details = result.get("details") if isinstance(result.get("details"), dict) else {}
    telemetry = details.get("telemetry") if isinstance(details.get("telemetry"), dict) else {}
    telemetry.update({
        "linkUsagePct": snapshot["usagePct"],
        "linkUsageAlertDescription": alert_description,
        "linkUsageRecoveryDescription": f"ocupação estimada do link normalizada: {summary}",
    })
    details["telemetry"] = telemetry
    result["details"] = details
    return snapshot


def technology_alert_email_body(actions, now=None):
    now = now or dt.datetime.now()
    lines = [
        "Monitoramento de Tecnologia - NanotechSoft",
        f"Data: {now.strftime('%d/%m/%Y %H:%M:%S')}",
        "",
    ]
    for action in actions:
        description = str(action.get("description") or "").strip()
        if description:
            lines.append(f"{action['type']}: {action['deviceName']} ({action['host']}) - {description}.")
        else:
            lines.append(
                f"{action['type']}: {action['deviceName']} ({action['host']}) - "
                f"{action['label']} em {action['value']:.1f}% (limite {action['limit']:.1f}%)."
            )
    lines.extend([
        "",
        "Abra o módulo Tecnologia do portal para consultar a medição e o equipamento.",
        "O aviso é repetido somente após o intervalo configurado enquanto o problema continuar.",
    ])
    return "\n".join(lines)


def technology_resource_alert_action(previous, value, limit, now, retry_after, reminder_after, recovery_margin):
    active = bool(previous and previous.get("ativo"))
    if value >= limit:
        if not active:
            return "ALERTA"
        if previous.get("ultimo_email_em") is None:
            last_attempt = previous.get("ultima_tentativa_em")
            if not last_attempt or now - last_attempt >= retry_after:
                return "ALERTA"
        elif now - previous["ultimo_email_em"] >= reminder_after:
            return "LEMBRETE"
    elif active and value <= max(0, limit - recovery_margin):
        return "RECUPERADO"
    return None


def technology_alert_telemetry(device, result):
    details = result.get("details") if isinstance(result.get("details"), dict) else {}
    telemetry = dict(details.get("telemetry")) if isinstance(details.get("telemetry"), dict) else {}
    if str(device.get("tipo") or "").upper() == "INTERNET":
        offline = str(result.get("status") or "").upper() == "OFFLINE"
        telemetry["internetDownState"] = 100 if offline else 0
        telemetry["internetDownAlertDescription"] = "o link de internet está sem resposta"
        telemetry["internetDownRecoveryDescription"] = "o link de internet voltou a responder"
    if str(device.get("tipo") or "").upper() == "ROTEADOR":
        status = str(result.get("status") or "").upper()
        failed = status in {"OFFLINE", "DEGRADADO"}
        reason = str(result.get("message") or "sem resposta").strip()
        telemetry["gatewayFailureState"] = 100 if failed else 0
        telemetry["gatewayFailureAlertDescription"] = (
            f"o gateway está {'sem resposta' if status == 'OFFLINE' else f'instável: {reason}'}"
        )
        telemetry["gatewayFailureRecoveryDescription"] = "o gateway voltou a responder normalmente"
    return telemetry


def process_technology_resource_alerts(devices, results, now=None):
    """Atualiza os limites e envia um único e-mail consolidado por coleta."""
    now = now or dt.datetime.now()
    alert_config = get_technology_alert_config()
    try:
        reminder_hours = max(1, float(os.environ.get("TECH_ALERT_REMINDER_HOURS") or 6))
    except (TypeError, ValueError):
        reminder_hours = 6
    try:
        recovery_margin = max(0, float(os.environ.get("TECH_ALERT_RECOVERY_MARGIN_PCT") or 5))
    except (TypeError, ValueError):
        recovery_margin = 5
    retry_after = dt.timedelta(minutes=15)
    reminder_after = dt.timedelta(hours=reminder_hours)
    actions = []
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    try:
        for device, result in zip(devices, results):
            telemetry = technology_alert_telemetry(device, result)
            for resource, (metric_key, limit_key, label, default_limit) in TECH_ALERT_RESOURCES.items():
                if not alert_config.get(TECH_ALERT_RESOURCE_CONFIG[resource], True):
                    continue
                raw_value = telemetry.get(metric_key)
                if raw_value is None:
                    continue
                try:
                    value = float(raw_value)
                    if resource == "LINK_USO":
                        limit = float(alert_config.get("linkUsageThresholdPct") or default_limit)
                    else:
                        limit = float(device.get(limit_key) or default_limit) if limit_key else float(default_limit)
                except (TypeError, ValueError):
                    continue
                cur.execute(
                    "SELECT * FROM tecnologia_alertas_recursos WHERE dispositivo_id=%s AND recurso=%s",
                    (int(device["id"]), resource),
                )
                previous = cur.fetchone()
                active = bool(previous and previous.get("ativo"))
                action_type = technology_resource_alert_action(
                    previous, value, limit, now, retry_after, reminder_after, recovery_margin,
                )
                if value >= limit:
                    if previous:
                        cur.execute(
                            """
                            UPDATE tecnologia_alertas_recursos
                            SET ativo=1, valor_atual=%s, limite_pct=%s,
                                disparado_em=IF(%s=0, %s, disparado_em),
                                recuperado_em=IF(%s=0, NULL, recuperado_em),
                                ultimo_email_em=IF(%s=0, NULL, ultimo_email_em),
                                ultima_tentativa_em=IF(%s IS NULL, ultima_tentativa_em, %s),
                                ultimo_erro=IF(%s=0, '', ultimo_erro)
                            WHERE dispositivo_id=%s AND recurso=%s
                            """,
                            (
                                value, limit, int(active), now, int(active), int(active),
                                action_type, now, int(active), int(device["id"]), resource,
                            ),
                        )
                    else:
                        cur.execute(
                            """
                            INSERT INTO tecnologia_alertas_recursos
                                (dispositivo_id, recurso, ativo, valor_atual, limite_pct,
                                 disparado_em, ultima_tentativa_em)
                            VALUES (%s, %s, 1, %s, %s, %s, %s)
                            """,
                            (int(device["id"]), resource, value, limit, now, now),
                        )
                elif active and value <= max(0, limit - recovery_margin):
                    action_type = "RECUPERADO"
                    cur.execute(
                        """
                        UPDATE tecnologia_alertas_recursos
                        SET ativo=0, valor_atual=%s, limite_pct=%s, recuperado_em=%s,
                            ultima_tentativa_em=%s, ultimo_erro=''
                        WHERE dispositivo_id=%s AND recurso=%s
                        """,
                        (value, limit, now, now, int(device["id"]), resource),
                    )
                elif previous:
                    cur.execute(
                        """
                        UPDATE tecnologia_alertas_recursos SET valor_atual=%s, limite_pct=%s
                        WHERE dispositivo_id=%s AND recurso=%s
                        """,
                        (value, limit, int(device["id"]), resource),
                    )
                if action_type:
                    description = ""
                    description_prefix = {
                        "INTERNET_QUEDA": "internetDown",
                        "LINK_LENTO": "linkSlow",
                        "GATEWAY_FALHA": "gatewayFailure",
                        "LINK_USO": "linkUsage",
                    }.get(resource)
                    if description_prefix:
                        description = str(
                            telemetry.get(
                                f"{description_prefix}{'RecoveryDescription' if action_type == 'RECUPERADO' else 'AlertDescription'}"
                            ) or ""
                        )
                    actions.append({
                        "deviceId": int(device["id"]),
                        "deviceName": device.get("nome") or device.get("host") or "Equipamento",
                        "host": device.get("host") or "", "resource": resource,
                        "label": label, "value": value, "limit": limit, "type": action_type,
                        "description": description,
                    })
        conn.commit()
        if not actions:
            return []
        has_problem = any(item["type"] != "RECUPERADO" for item in actions)
        subject = "[NanotechSoft] Alerta de internet ou recursos" if has_problem else "[NanotechSoft] Monitoramento normalizado"
        try:
            send_technology_email(subject, technology_alert_email_body(actions, now=now))
        except Exception as exc:
            error = technology_smtp_error_message(exc)[:500]
            for item in actions:
                cur.execute(
                    "UPDATE tecnologia_alertas_recursos SET ultimo_erro=%s WHERE dispositivo_id=%s AND recurso=%s",
                    (error, item["deviceId"], item["resource"]),
                )
            conn.commit()
            print(f"[tecnologia] e-mail de alerta não enviado: {error}", file=sys.stderr)
        else:
            cur.execute("UPDATE tecnologia_alertas_recursos SET ultimo_erro='' WHERE ultimo_erro<>''")
            for item in actions:
                cur.execute(
                    """
                    UPDATE tecnologia_alertas_recursos SET ultimo_email_em=%s, ultimo_erro=''
                    WHERE dispositivo_id=%s AND recurso=%s
                    """,
                    (now, item["deviceId"], item["resource"]),
                )
            conn.commit()
        return actions
    finally:
        cur.close()
        conn.close()


def get_technology_alert_status():
    config = technology_email_config()
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT COUNT(CASE WHEN ativo=1 THEN 1 END) AS ativos,
               MAX(ultimo_email_em) AS ultimo_email_em
        FROM tecnologia_alertas_recursos
        """
    )
    summary = cur.fetchone() or {}
    cur.execute(
        "SELECT ultimo_erro FROM tecnologia_alertas_recursos WHERE ultimo_erro <> '' ORDER BY updated_at DESC LIMIT 1"
    )
    error = cur.fetchone()
    cur.close()
    conn.close()
    last_email = summary.get("ultimo_email_em")
    return {
        "configured": config["configured"], "recipient": config["recipient"],
        "sender": config["sender"], "source": config["source"],
        "accountName": config["accountName"],
        "activeCount": int(summary.get("ativos") or 0),
        "lastEmailAt": last_email.isoformat(timespec="seconds") if last_email else None,
        "lastError": (error or {}).get("ultimo_erro") or "",
    }


def get_technology_devices(active_only=False):
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    active_filter = "WHERE d.ativo=1" if active_only else ""
    cur.execute(
        f"""
        SELECT d.*,
               latest.status AS ultima_status,
               latest.latencia_ms AS ultima_latencia_ms,
               latest.perda_pct AS ultima_perda_pct,
               latest.jitter_ms AS ultima_jitter_ms,
               latest.servico_ok AS ultima_servico_ok,
               latest.mensagem AS ultima_mensagem,
               latest.detalhes AS ultima_detalhes,
               latest.verificado_em AS ultima_verificado_em,
               stats.disponibilidade_24h,
               stats.latencia_media_24h,
               stats.perda_media_24h,
               stats.checagens_24h
        FROM tecnologia_dispositivos d
        LEFT JOIN tecnologia_metricas latest ON latest.id = (
            SELECT m.id FROM tecnologia_metricas m
            WHERE m.dispositivo_id=d.id
            ORDER BY m.verificado_em DESC, m.id DESC LIMIT 1
        )
        LEFT JOIN (
            SELECT dispositivo_id,
                   ROUND(AVG(status <> 'OFFLINE') * 100, 2) AS disponibilidade_24h,
                   ROUND(AVG(latencia_ms), 2) AS latencia_media_24h,
                   ROUND(AVG(perda_pct), 2) AS perda_media_24h,
                   COUNT(*) AS checagens_24h
            FROM tecnologia_metricas
            WHERE verificado_em >= NOW() - INTERVAL 24 HOUR
            GROUP BY dispositivo_id
        ) stats ON stats.dispositivo_id=d.id
        {active_filter}
        ORDER BY FIELD(d.tipo, 'INTERNET', 'ROTEADOR', 'SERVIDOR', 'COMPUTADOR', 'NOTEBOOK', 'NVR', 'RELOGIO_PONTO', 'IMPRESSORA', 'OUTRO'), d.nome
        """
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


def technology_public_speed(row):
    if not row:
        return None
    checked_at = row.get("verificado_em")
    return {
        "id": int(row["id"]),
        "deviceId": int(row["dispositivo_id"]),
        "status": row.get("status") or "FALHA",
        "downloadMbps": float(row["download_mbps"]) if row.get("download_mbps") is not None else None,
        "uploadMbps": float(row["upload_mbps"]) if row.get("upload_mbps") is not None else None,
        "latencyMs": float(row["latencia_ms"]) if row.get("latencia_ms") is not None else None,
        "message": row.get("mensagem") or "",
        "checkedAt": technology_db_timestamp_iso(checked_at),
    }


def get_latest_technology_speed():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT v.*, d.download_alerta_mbps, d.upload_alerta_mbps
        FROM tecnologia_velocidade v
        JOIN tecnologia_dispositivos d ON d.id=v.dispositivo_id
        ORDER BY v.verificado_em DESC, v.id DESC LIMIT 1
        """
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        return None
    result = technology_public_speed(row)
    result["downloadAlertMbps"] = float(row.get("download_alerta_mbps") or 50)
    result["uploadAlertMbps"] = float(row.get("upload_alerta_mbps") or 10)
    return result


def process_technology_link_speed_alert(internet, speed):
    if not speed or str(speed.get("status") or "").upper() == "FALHA":
        return []
    download = speed.get("downloadMbps")
    upload = speed.get("uploadMbps")
    if download is None or upload is None:
        return []
    minimum_download = float(internet.get("download_alerta_mbps") or 50)
    minimum_upload = float(internet.get("upload_alerta_mbps") or 10)
    low_download = float(download) < minimum_download
    low_upload = float(upload) < minimum_upload
    low_parts = []
    if low_download:
        low_parts.append(f"download baixo: {float(download):.1f} Mbps, mínimo {minimum_download:.1f} Mbps")
    if low_upload:
        low_parts.append(f"upload baixo: {float(upload):.1f} Mbps, mínimo {minimum_upload:.1f} Mbps")
    telemetry = {
        "linkSlowState": 100 if low_download or low_upload else 0,
        "linkSlowAlertDescription": "; ".join(low_parts),
        "linkSlowRecoveryDescription": (
            f"velocidade normalizada: download {float(download):.1f} Mbps e "
            f"upload {float(upload):.1f} Mbps"
        ),
    }
    return process_technology_resource_alerts(
        [internet],
        [{"status": speed.get("status"), "details": {"telemetry": telemetry}}],
    )


def collect_technology_speed(force=False):
    with _technology_speed_lock:
        interval = max(300, int(os.environ.get("TECH_SPEED_INTERVAL_SECONDS", "1800")))
        devices = get_technology_devices(active_only=True)
        internet = next((row for row in devices if row.get("tipo") == "INTERNET"), None)
        if not internet:
            raise ValueError("cadastre um equipamento do tipo INTERNET para medir o link")
        conn = get_conn()
        cur = conn.cursor(dictionary=True)
        cur.execute(
            """
            SELECT *, TIMESTAMPDIFF(SECOND, verificado_em, NOW()) AS age_seconds
            FROM tecnologia_velocidade
            WHERE dispositivo_id=%s ORDER BY verificado_em DESC, id DESC LIMIT 1
            """,
            (int(internet["id"]),),
        )
        latest = cur.fetchone()
        if not force and latest and latest.get("verificado_em"):
            age = max(0, float(latest.get("age_seconds") or 0))
            if age < interval:
                cur.close()
                conn.close()
                public_speed = technology_public_speed(latest)
                process_technology_link_speed_alert(internet, public_speed)
                return public_speed
        result = measure_internet_speed()
        if result.get("status") == "OK":
            low_download = float(result.get("downloadMbps") or 0) < float(internet.get("download_alerta_mbps") or 50)
            low_upload = float(result.get("uploadMbps") or 0) < float(internet.get("upload_alerta_mbps") or 10)
            if low_download or low_upload:
                result["status"] = "DEGRADADO"
        cur.execute(
            """
            INSERT INTO tecnologia_velocidade
                (dispositivo_id, status, download_mbps, upload_mbps, latencia_ms, mensagem, detalhes)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                int(internet["id"]), result.get("status") or "FALHA",
                result.get("downloadMbps"), result.get("uploadMbps"), result.get("latencyMs"),
                result.get("message") or "", json.dumps(result.get("details") or {}, ensure_ascii=False),
            ),
        )
        speed_id = int(cur.lastrowid)
        cur.execute("DELETE FROM tecnologia_velocidade WHERE verificado_em < NOW() - INTERVAL 90 DAY")
        conn.commit()
        cur.execute("SELECT * FROM tecnologia_velocidade WHERE id=%s", (speed_id,))
        saved = cur.fetchone()
        cur.close()
        conn.close()
        public_speed = technology_public_speed(saved)
        process_technology_link_speed_alert(internet, public_speed)
        return public_speed


def collect_technology_metrics(device_ids=None):
    requested = {int(item) for item in (device_ids or [])}
    with _technology_probe_lock:
        rows = get_technology_devices(active_only=True)
        if requested:
            rows = [row for row in rows if int(row["id"]) in requested]
        if not rows:
            return []
        workers = min(16, len(rows))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            results = list(executor.map(probe_device, rows))
        if not requested:
            alert_config = get_technology_alert_config()
            if alert_config.get("notifyLinkUsage"):
                technology_apply_link_usage_telemetry(rows, results, alert_config)
        conn = get_conn()
        cur = conn.cursor()
        for device, result in zip(rows, results):
            cur.execute(
                """
                INSERT INTO tecnologia_metricas
                    (dispositivo_id, status, latencia_ms, perda_pct, jitter_ms,
                     servico_ok, mensagem, detalhes)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    int(device["id"]),
                    result["status"],
                    result.get("latencyMs"),
                    result.get("packetLossPct") or 0,
                    result.get("jitterMs"),
                    result.get("serviceOk"),
                    result.get("message") or "",
                    json.dumps(result.get("details") or {}, ensure_ascii=False),
                ),
            )
        cur.execute("DELETE FROM tecnologia_metricas WHERE verificado_em < NOW() - INTERVAL 90 DAY")
        conn.commit()
        cur.close()
        conn.close()
        process_technology_resource_alerts(rows, results)
        return [
            {"deviceId": int(device["id"]), **result}
            for device, result in zip(rows, results)
        ]


def _technology_monitor_loop():
    interval = max(15, int(os.environ.get("TECH_MONITOR_INTERVAL_SECONDS", "60")))
    while True:
        try:
            ensure_database()
            collect_technology_metrics()
            collect_technology_speed()
        except Exception as exc:
            print(f"[tecnologia] falha na coleta: {type(exc).__name__}: {exc}", file=sys.stderr)
        time.sleep(interval)


def start_technology_monitor():
    global _technology_monitor_thread
    if CLOUD_READ_ONLY:
        return
    with _technology_monitor_lock:
        if _technology_monitor_thread and _technology_monitor_thread.is_alive():
            return
        _technology_monitor_thread = threading.Thread(
            target=_technology_monitor_loop,
            name="tecnologia-monitor",
            daemon=True,
        )
        _technology_monitor_thread.start()


def technology_admin_or_error():
    usuario = current_user_or_logout()
    if not usuario or not user_is_admin(usuario):
        return jsonify({"erro": "somente administradores podem alterar o monitoramento"}), 403
    return None


TECHNOLOGY_BACKUP_STATUSES = {"RUNNING", "SUCCESS", "FAILED", "SKIPPED"}


def technology_backup_times(value):
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",")]
    if not isinstance(value, list):
        raise ValueError("horários devem ser uma lista JSON")
    times = []
    for item in value:
        text = str(item or "").strip()
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
            raise ValueError(f"horário inválido: {text or '(vazio)'}")
        if text not in times:
            times.append(text)
    if not times or len(times) > 12:
        raise ValueError("informe entre 1 e 12 horários por dia")
    return sorted(times)


def technology_backup_operating_windows(value, *, required=False):
    if value in (None, "", {}):
        if required:
            raise ValueError("selecione ao menos um dia e uma janela de execução")
        return {}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("janelas de execução inválidas") from exc
    if not isinstance(value, dict):
        raise ValueError("janelas de execução devem ser um objeto JSON")
    windows = {}
    for raw_weekday, raw_window in value.items():
        try:
            weekday = int(raw_weekday)
        except (TypeError, ValueError) as exc:
            raise ValueError("dia da semana inválido nas janelas de execução") from exc
        if weekday < 0 or weekday > 6 or not isinstance(raw_window, dict):
            raise ValueError("dia da semana inválido nas janelas de execução")
        start = str(raw_window.get("start") or "").strip()
        end = str(raw_window.get("end") or "").strip()
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", start):
            raise ValueError(f"início inválido para o dia {weekday}")
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", end) or end <= start:
            raise ValueError(f"fim inválido para o dia {weekday}")
        window = {"start": start, "end": end}
        if raw_window.get("times") not in (None, "", []):
            day_times = technology_backup_times(raw_window.get("times"))
            if any(not (start <= scheduled < end) for scheduled in day_times):
                raise ValueError(f"horário fora da janela do dia {weekday}")
            window["times"] = day_times
        windows[str(weekday)] = window
    if required and not windows:
        raise ValueError("selecione ao menos um dia e uma janela de execução")
    return {key: windows[key] for key in sorted(windows, key=int)}


def normalize_technology_backup_payload(payload):
    data = payload if isinstance(payload, dict) else {}

    def required(name, label, maximum):
        value = str(data.get(name) or "").strip()
        if not value:
            raise ValueError(f"{label} é obrigatório")
        if len(value) > maximum:
            raise ValueError(f"{label} excede {maximum} caracteres")
        return value

    timezone_name = str(data.get("timezone") or "America/Sao_Paulo").strip()
    try:
        ZoneInfo(timezone_name)
    except (KeyError, ValueError) as exc:
        raise ValueError("fuso horário inválido") from exc
    password_env = str(data.get("passwordEnv") or "NANOTECH_BACKUP_DB_PASSWORD").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,159}", password_env):
        raise ValueError("variável da senha inválida")

    def integer(name, default, minimum, maximum):
        try:
            value = int(data.get(name, default))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} inválido") from exc
        if value < minimum or value > maximum:
            raise ValueError(f"{name} deve ficar entre {minimum} e {maximum}")
        return value

    db_type = str(data.get("databaseType") or "MYSQL").strip().upper()
    if db_type not in {"MYSQL", "MARIADB", "FILES"}:
        raise ValueError("tipo de backup deve ser MySQL, MariaDB ou arquivos")
    source_paths = data.get("sourcePaths") or []
    if isinstance(source_paths, str):
        source_paths = [line.strip() for line in source_paths.splitlines() if line.strip()]
    if not isinstance(source_paths, list):
        raise ValueError("origens de arquivos devem ser uma lista JSON")
    source_paths = list(dict.fromkeys(str(item or "").strip() for item in source_paths if str(item or "").strip()))
    if any(len(path) > 1000 or "\0" in path for path in source_paths):
        raise ValueError("caminho de origem inválido")
    if db_type == "FILES":
        if not source_paths or len(source_paths) > 20:
            raise ValueError("informe entre 1 e 20 arquivos ou pastas de origem")
        database_host = str(data.get("databaseHost") or "").strip()
        database_name = str(data.get("databaseName") or "").strip()
        database_user = str(data.get("databaseUser") or "").strip()
    else:
        source_paths = []
        database_host = required("databaseHost", "host do banco", 253)
        database_name = required("databaseName", "nome do banco", 160)
        database_user = required("databaseUser", "usuário do banco", 160)
        if not re.fullmatch(r"[A-Za-z0-9_.:-]+", database_host):
            raise ValueError("host do banco inválido")
        if not re.fullmatch(r"[A-Za-z0-9_]+", database_name):
            raise ValueError("nome do banco inválido")
        if not re.fullmatch(r"[A-Za-z0-9_.@-]+", database_user):
            raise ValueError("usuário do banco inválido")
    raw_operating_windows = data.get("operatingWindows")
    if raw_operating_windows in (None, "", {}):
        raw_operating_windows = {
            str(day): {"start": "00:00", "end": "23:59"}
            for day in range(7)
        }
    operating_windows = technology_backup_operating_windows(
        raw_operating_windows, required=True
    )
    times = technology_backup_times(data.get("times") or [])
    if not any(
        window["start"] <= scheduled < window["end"]
        for window in operating_windows.values()
        for scheduled in (window.get("times") or times)
    ):
        raise ValueError("nenhum horário programado está dentro das janelas de execução")
    return {
        "nome": required("name", "nome", 160),
        "maquina": required("machine", "máquina executora", 160),
        "banco_tipo": db_type,
        "banco_host": database_host,
        "banco_porta": integer("databasePort", 3306, 1, 65535),
        "banco_nome": database_name,
        "banco_usuario": database_user,
        "senha_variavel": password_env,
        "origens_path": json.dumps(source_paths, ensure_ascii=False),
        "destino_path": required("destinationPath", "pasta de destino", 1000),
        "nuvem_path": str(data.get("cloudSyncPath") or "").strip()[:1000],
        "horarios": json.dumps(times, ensure_ascii=False),
        "janelas_execucao": json.dumps(operating_windows, ensure_ascii=False),
        "timezone": timezone_name,
        "retencao_diaria_dias": integer("dailyRetentionDays", 7, 1, 365),
        "retencao_semanal_semanas": integer("weeklyRetentionWeeks", 5, 1, 260),
        "retencao_mensal_meses": integer("monthlyRetentionMonths", 12, 1, 120),
        "ativo": 1 if data.get("active", True) else 0,
    }


def technology_backup_next_run(times, timezone_name, now=None, operating_windows=None):
    schedule = technology_backup_times(times)
    windows = technology_backup_operating_windows(operating_windows)
    zone = ZoneInfo(timezone_name)
    current = now or dt.datetime.now(dt.UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=dt.UTC)
    local_now = current.astimezone(zone)
    for day_offset in range(8):
        day = local_now.date() + dt.timedelta(days=day_offset)
        window = windows.get(str(day.weekday())) if windows else None
        if windows and not window:
            continue
        for item in (window.get("times") or schedule) if window else schedule:
            if window and not (window["start"] <= item < window["end"]):
                continue
            hour, minute = (int(part) for part in item.split(":"))
            candidate = dt.datetime.combine(day, dt.time(hour, minute), zone)
            if candidate > local_now:
                return candidate.isoformat(timespec="minutes")
    return ""


def technology_backup_json_list(value):
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def technology_public_backup(row):
    times = technology_backup_json_list(row.get("horarios"))
    operating_windows = technology_backup_operating_windows(row.get("janelas_execucao"))
    last_seen = row.get("ultimo_contato_em")
    last_status = str(row.get("ultima_status") or "")
    if not row.get("ativo"):
        health = "DISABLED"
    elif not last_seen:
        health = "WAITING"
    elif dt.datetime.now(dt.UTC) - (last_seen.replace(tzinfo=dt.UTC) if last_seen.tzinfo is None else last_seen) > dt.timedelta(minutes=10):
        health = "OFFLINE"
    elif last_status == "FAILED":
        health = "WARNING"
    else:
        health = "ONLINE"
    return {
        "id": int(row["id"]),
        "name": row.get("nome") or "",
        "machine": row.get("maquina") or "",
        "agentId": row.get("agente_id") or "",
        "databaseType": row.get("banco_tipo") or "MYSQL",
        "databaseHost": row.get("banco_host") or "",
        "databasePort": int(row.get("banco_porta") or 3306),
        "databaseName": row.get("banco_nome") or "",
        "databaseUser": row.get("banco_usuario") or "",
        "passwordEnv": row.get("senha_variavel") or "NANOTECH_BACKUP_DB_PASSWORD",
        "sourcePaths": technology_backup_json_list(row.get("origens_path")),
        "destinationPath": row.get("destino_path") or "",
        "cloudSyncPath": row.get("nuvem_path") or "",
        "times": times,
        "operatingWindows": operating_windows,
        "timezone": row.get("timezone") or "America/Sao_Paulo",
        "dailyRetentionDays": int(row.get("retencao_diaria_dias") or 7),
        "weeklyRetentionWeeks": int(row.get("retencao_semanal_semanas") or 5),
        "monthlyRetentionMonths": int(row.get("retencao_mensal_meses") or 12),
        "active": bool(row.get("ativo")),
        "health": health,
        "healthMessage": {
            "DISABLED": "Plano desativado.",
            "WAITING": "Nenhum contato recebido do agente; backup ainda não confirmado.",
            "OFFLINE": "Erro: agente sem contato há mais de 10 minutos. Novos backups não confirmados; verifique o serviço e o disco de destino.",
            "WARNING": "Erro na última execução do backup. Verifique a mensagem no histórico.",
            "ONLINE": "Agente conectado. O contato não verifica a disponibilidade atual dos arquivos no destino.",
        }[health],
        "lastSeenAt": technology_db_timestamp_iso(last_seen) if last_seen else "",
        "agentVersion": row.get("agente_versao") or "",
        "forcePending": bool(row.get("forcar_execucao_id")),
        "forceRequestedAt": technology_db_timestamp_iso(row.get("forcar_execucao_em")) if row.get("forcar_execucao_em") else "",
        "nextRunAt": technology_backup_next_run(
            times,
            row.get("timezone") or "America/Sao_Paulo",
            operating_windows=operating_windows,
        ) if row.get("ativo") else "",
        "lastRun": ({
            "status": last_status,
            "completedAt": technology_db_timestamp_iso(row.get("ultima_conclusao")) if row.get("ultima_conclusao") else "",
            "filePath": row.get("ultimo_arquivo") or "",
            "sizeBytes": int(row["ultimo_tamanho"]) if row.get("ultimo_tamanho") is not None else None,
            "message": row.get("ultima_mensagem") or "",
        } if row.get("ultima_execucao_id") else None),
    }


def get_technology_backups():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT b.*, e.execucao_id AS ultima_execucao_id, e.status AS ultima_status,
               e.concluido_em AS ultima_conclusao, e.arquivo_path AS ultimo_arquivo,
               e.tamanho_bytes AS ultimo_tamanho, e.mensagem AS ultima_mensagem
        FROM tecnologia_backups b
        LEFT JOIN tecnologia_backup_execucoes e ON e.id = (
            SELECT x.id FROM tecnologia_backup_execucoes x
            WHERE x.backup_id=b.id ORDER BY x.recebido_em DESC, x.id DESC LIMIT 1
        )
        ORDER BY b.ativo DESC, b.nome ASC, b.id ASC
        """
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


def technology_backup_setup(row, token):
    agent_id = row.get("agente_id") or row.get("agentId")
    base = technology_backup_agent_base_url()
    return {
        "fileName": f"nanotech-backup-{agent_id}.json",
        "bootstrap": {
            "schemaVersion": 1,
            "configUrl": f"{base}/apps/tecnologia/api/backup/agent/{agent_id}/config",
            "reportUrl": f"{base}/apps/tecnologia/api/backup/agent/{agent_id}/report",
            "agentId": agent_id,
            "agentToken": token,
            "pollSeconds": 60,
        },
    }


def technology_backup_agent_base_url():
    configured = str(os.environ.get("TECH_BACKUP_AGENT_BASE_URL") or "").strip()
    if configured:
        parsed = urllib.parse.urlsplit(configured)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.query or parsed.fragment:
            raise ValueError("TECH_BACKUP_AGENT_BASE_URL deve ser uma URL HTTP(S) válida")
        return configured.rstrip("/")
    return request.host_url.rstrip("/")


def technology_backup_find(backup_id):
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM tecnologia_backups WHERE id=%s LIMIT 1", (backup_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row


def technology_backup_agent_or_error(agent_id):
    authorization = str(request.headers.get("Authorization") or "")
    token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest() if token else ""
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM tecnologia_backups WHERE agente_id=%s LIMIT 1", (agent_id,))
    row = cur.fetchone()
    if not row or not token_hash or not hmac.compare_digest(token_hash, str(row.get("agente_token_hash") or "")):
        cur.close()
        conn.close()
        return None, None, (jsonify({"erro": "agente ou token inválido"}), 401)
    return conn, cur, row


def technology_backup_parse_timestamp(value):
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("data do relatório inválida") from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(dt.UTC).replace(tzinfo=None)
    return parsed


@app.route("/apps/tecnologia/api/backup/jobs")
@login_required
def tecnologia_backup_jobs_api():
    rows = get_technology_backups()
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT e.*, b.nome AS backup_nome, b.maquina
        FROM tecnologia_backup_execucoes e
        JOIN tecnologia_backups b ON b.id=e.backup_id
        ORDER BY e.recebido_em DESC, e.id DESC LIMIT 100
        """
    )
    executions = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify({
        "jobs": [technology_public_backup(row) for row in rows],
        "executions": [{
            "id": int(row["id"]), "jobId": int(row["backup_id"]),
            "jobName": row.get("backup_nome") or "", "machine": row.get("maquina") or "",
            "executionId": row.get("execucao_id") or "", "scheduledTime": row.get("horario_programado") or "",
            "status": row.get("status") or "", "startedAt": technology_db_timestamp_iso(row.get("iniciado_em")) if row.get("iniciado_em") else "",
            "completedAt": technology_db_timestamp_iso(row.get("concluido_em")) if row.get("concluido_em") else "",
            "filePath": row.get("arquivo_path") or "", "sizeBytes": int(row["tamanho_bytes"]) if row.get("tamanho_bytes") is not None else None,
            "sha256": row.get("sha256") or "", "tiers": [item for item in str(row.get("camadas") or "").split(",") if item],
            "message": row.get("mensagem") or "",
        } for row in executions],
    })


@app.route("/apps/tecnologia/api/backup/jobs", methods=["POST"])
@login_required
def tecnologia_backup_create_api():
    denied = technology_admin_or_error()
    if denied:
        return denied
    try:
        data = normalize_technology_backup_payload(request.get_json(silent=True) or {})
    except (TypeError, ValueError) as exc:
        return jsonify({"erro": str(exc)}), 400
    token = secrets.token_urlsafe(32)
    data.update({
        "agente_id": f"backup-{secrets.token_hex(8)}",
        "agente_token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
    })
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO tecnologia_backups
            (nome, maquina, agente_id, agente_token_hash, banco_tipo, banco_host,
             banco_porta, banco_nome, banco_usuario, senha_variavel, origens_path, destino_path,
             nuvem_path, horarios, janelas_execucao, timezone, retencao_diaria_dias,
             retencao_semanal_semanas, retencao_mensal_meses, ativo)
        VALUES (%(nome)s, %(maquina)s, %(agente_id)s, %(agente_token_hash)s,
                %(banco_tipo)s, %(banco_host)s, %(banco_porta)s, %(banco_nome)s,
                %(banco_usuario)s, %(senha_variavel)s, %(origens_path)s, %(destino_path)s,
                %(nuvem_path)s, %(horarios)s, %(janelas_execucao)s, %(timezone)s,
                %(retencao_diaria_dias)s, %(retencao_semanal_semanas)s,
                %(retencao_mensal_meses)s, %(ativo)s)
        """,
        data,
    )
    backup_id = int(cur.lastrowid)
    conn.commit()
    cur.close()
    conn.close()
    row = technology_backup_find(backup_id)
    return jsonify({"job": technology_public_backup(row), "setup": technology_backup_setup(row, token)}), 201


@app.route("/apps/tecnologia/api/backup/jobs/<int:backup_id>", methods=["PUT", "DELETE"])
@login_required
def tecnologia_backup_job_api(backup_id):
    denied = technology_admin_or_error()
    if denied:
        return denied
    conn = get_conn()
    cur = conn.cursor()
    if request.method == "DELETE":
        cur.execute("DELETE FROM tecnologia_backups WHERE id=%s", (backup_id,))
        changed = cur.rowcount
        conn.commit()
        cur.close()
        conn.close()
        return ("", 204) if changed else (jsonify({"erro": "plano de backup não encontrado"}), 404)
    if not technology_backup_find(backup_id):
        cur.close()
        conn.close()
        return jsonify({"erro": "plano de backup não encontrado"}), 404
    try:
        data = normalize_technology_backup_payload(request.get_json(silent=True) or {})
    except (TypeError, ValueError) as exc:
        cur.close()
        conn.close()
        return jsonify({"erro": str(exc)}), 400
    data["id"] = backup_id
    cur.execute(
        """
        UPDATE tecnologia_backups SET nome=%(nome)s, maquina=%(maquina)s,
            banco_tipo=%(banco_tipo)s, banco_host=%(banco_host)s,
            banco_porta=%(banco_porta)s, banco_nome=%(banco_nome)s,
            banco_usuario=%(banco_usuario)s, senha_variavel=%(senha_variavel)s,
            origens_path=%(origens_path)s, destino_path=%(destino_path)s, nuvem_path=%(nuvem_path)s,
            horarios=%(horarios)s, janelas_execucao=%(janelas_execucao)s, timezone=%(timezone)s,
            retencao_diaria_dias=%(retencao_diaria_dias)s,
            retencao_semanal_semanas=%(retencao_semanal_semanas)s,
            retencao_mensal_meses=%(retencao_mensal_meses)s, ativo=%(ativo)s
        WHERE id=%(id)s
        """,
        data,
    )
    conn.commit()
    cur.close()
    conn.close()
    return jsonify({"job": technology_public_backup(technology_backup_find(backup_id))})


@app.route("/apps/tecnologia/api/backup/jobs/<int:backup_id>/rotate-token", methods=["POST"])
@login_required
def tecnologia_backup_rotate_token_api(backup_id):
    denied = technology_admin_or_error()
    if denied:
        return denied
    row = technology_backup_find(backup_id)
    if not row:
        return jsonify({"erro": "plano de backup não encontrado"}), 404
    token = secrets.token_urlsafe(32)
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "UPDATE tecnologia_backups SET agente_token_hash=%s, ultimo_contato_em=NULL WHERE id=%s",
        (hashlib.sha256(token.encode("utf-8")).hexdigest(), backup_id),
    )
    conn.commit()
    cur.close()
    conn.close()
    return jsonify({"setup": technology_backup_setup(row, token)})


@app.route("/apps/tecnologia/api/backup/jobs/<int:backup_id>/run-now", methods=["POST"])
@login_required
def tecnologia_backup_run_now_api(backup_id):
    denied = technology_admin_or_error()
    if denied:
        return denied
    request_id = secrets.token_hex(16)
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        """
        UPDATE tecnologia_backups
        SET forcar_execucao_id=%s, forcar_execucao_em=UTC_TIMESTAMP(3)
        WHERE id=%s AND ativo=1
          AND (forcar_execucao_id='' OR forcar_execucao_id IS NULL)
        """,
        (request_id, backup_id),
    )
    changed = cur.rowcount
    conn.commit()
    cur.close()
    conn.close()
    row = technology_backup_find(backup_id)
    if not row:
        return jsonify({"erro": "plano de backup não encontrado"}), 404
    if not row.get("ativo"):
        return jsonify({"erro": "ative o plano antes de forçar o backup"}), 409
    if not changed:
        return jsonify({"erro": "já existe uma execução forçada aguardando o agente"}), 409
    return jsonify({
        "ok": True,
        "message": "Backup solicitado; o agente iniciará em até um minuto.",
        "job": technology_public_backup(row),
    }), 202


@app.route("/apps/tecnologia/api/backup/agent-script")
@login_required
def tecnologia_backup_agent_script_api():
    denied = technology_admin_or_error()
    if denied:
        return denied
    return send_file(
        BASE_DIR / "tools" / "technology_backup_agent.py",
        mimetype="text/x-python",
        as_attachment=True,
        download_name="technology_backup_agent.py",
    )


@app.route("/apps/tecnologia/api/backup/windows-installer")
@login_required
def tecnologia_backup_windows_installer_api():
    denied = technology_admin_or_error()
    if denied:
        return denied
    return send_file(
        BASE_DIR / "tools" / "install_technology_backup_windows.ps1",
        mimetype="text/plain",
        as_attachment=True,
        download_name="install_technology_backup_windows.ps1",
    )


@app.route("/apps/tecnologia/api/backup/agent/<agent_id>/config")
def tecnologia_backup_agent_config_api(agent_id):
    conn, cur, row_or_error = technology_backup_agent_or_error(agent_id)
    if conn is None:
        return row_or_error
    row = row_or_error
    version = str(request.headers.get("X-Backup-Agent-Version") or "")[:40]
    cur.execute(
        "UPDATE tecnologia_backups SET ultimo_contato_em=UTC_TIMESTAMP(3), agente_versao=%s WHERE id=%s",
        (version, row["id"]),
    )
    conn.commit()
    cur.close()
    conn.close()
    job = technology_public_backup(row)
    for private_field in ("id", "health", "lastSeenAt", "agentVersion", "nextRunAt", "lastRun", "forcePending", "forceRequestedAt"):
        job.pop(private_field, None)
    job["forceRequestId"] = str(row.get("forcar_execucao_id") or "")
    return jsonify({"schemaVersion": 1, "serverTime": dt.datetime.now(dt.UTC).isoformat(), "job": job})


@app.route("/apps/tecnologia/api/backup/agent/<agent_id>/report", methods=["POST"])
def tecnologia_backup_agent_report_api(agent_id):
    conn, cur, row_or_error = technology_backup_agent_or_error(agent_id)
    if conn is None:
        return row_or_error
    row = row_or_error
    payload = request.get_json(silent=True) or {}
    status = str(payload.get("status") or "").upper()
    execution_id = str(payload.get("executionId") or "").strip()
    force_request_id = str(payload.get("forceRequestId") or "").strip()
    if status not in TECHNOLOGY_BACKUP_STATUSES or not execution_id or len(execution_id) > 120:
        cur.close()
        conn.close()
        return jsonify({"erro": "relatório de execução inválido"}), 400
    if force_request_id and not re.fullmatch(r"[a-f0-9]{32}", force_request_id):
        cur.close()
        conn.close()
        return jsonify({"erro": "identificador de execução forçada inválido"}), 400
    try:
        started_at = technology_backup_parse_timestamp(payload.get("startedAt"))
        completed_at = technology_backup_parse_timestamp(payload.get("completedAt"))
        size_bytes = None if payload.get("sizeBytes") is None else max(0, int(payload.get("sizeBytes")))
    except (TypeError, ValueError) as exc:
        cur.close()
        conn.close()
        return jsonify({"erro": str(exc)}), 400
    sha256 = str(payload.get("sha256") or "").lower().strip()
    if sha256 and not re.fullmatch(r"[a-f0-9]{64}", sha256):
        cur.close()
        conn.close()
        return jsonify({"erro": "checksum SHA-256 inválido"}), 400
    tiers = payload.get("tiers") if isinstance(payload.get("tiers"), list) else []
    cur.execute(
        """
        INSERT INTO tecnologia_backup_execucoes
            (backup_id, execucao_id, horario_programado, status, iniciado_em,
             concluido_em, arquivo_path, tamanho_bytes, sha256, camadas, mensagem, detalhes)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE status=VALUES(status), iniciado_em=VALUES(iniciado_em),
            concluido_em=VALUES(concluido_em), arquivo_path=VALUES(arquivo_path),
            tamanho_bytes=VALUES(tamanho_bytes), sha256=VALUES(sha256),
            camadas=VALUES(camadas), mensagem=VALUES(mensagem),
            detalhes=VALUES(detalhes), recebido_em=UTC_TIMESTAMP(3)
        """,
        (
            row["id"], execution_id, str(payload.get("scheduledTime") or "")[:5], status,
            started_at, completed_at, str(payload.get("filePath") or "")[:1200], size_bytes,
            sha256, ",".join(str(item)[:30] for item in tiers[:5]),
            str(payload.get("message") or "")[:1000],
            json.dumps(payload.get("details") if isinstance(payload.get("details"), dict) else {}, ensure_ascii=False),
        ),
    )
    cur.execute(
        "UPDATE tecnologia_backups SET ultimo_contato_em=UTC_TIMESTAMP(3), agente_versao=%s WHERE id=%s",
        (str(request.headers.get("X-Backup-Agent-Version") or "")[:40], row["id"]),
    )
    if status in {"SUCCESS", "SKIPPED"} and force_request_id:
        cur.execute(
            """
            UPDATE tecnologia_backups
            SET forcar_execucao_id='', forcar_execucao_em=NULL
            WHERE id=%s AND forcar_execucao_id=%s
            """,
            (row["id"], force_request_id),
        )
    conn.commit()
    cur.close()
    conn.close()
    return jsonify({"ok": True})


def is_arduino_device(row):
    configured = os.environ.get("AUTOMACAO_ARDUINO_DEVICE_ID", "").strip()
    if configured:
        return str(row.get("id")) == configured
    return configured_client_id() == "rio-branco" and row.get("host") == "192.168.200.2"


def arduino_snapshot(device_id=None):
    if CLOUD_READ_ONLY:
        return arduino_unavailable("indisponivel", "Leituras ao vivo disponíveis somente no ambiente local.")
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT id, nome, host, porta, ativo FROM tecnologia_dispositivos")
        devices = [row for row in cur.fetchall() if is_arduino_device(row)]
    finally:
        cur.close()
        conn.close()
    device = next((row for row in devices if device_id is None or int(row["id"]) == device_id), None)
    if not device:
        return arduino_unavailable("nao_configurado", "Arduino não vinculado a um equipamento de Tecnologia neste ambiente.")
    try:
        result = dict(read_arduino(device))
    except ValueError as exc:
        result = arduino_unavailable("erro", str(exc))
    result.update(deviceId=int(device["id"]), name=device["nome"], host=device["host"])
    return result


@app.route("/apps/automacao/api/arduino")
@app.route("/apps/tecnologia/api/sensors/<int:device_id>")
@app.route("/apps/tecnologia/api/network/<int:device_id>/sensors")
@login_required
def arduino_live_api(device_id=None):
    response = jsonify(arduino_snapshot(device_id))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/apps/tecnologia/api/network")
@login_required
def tecnologia_network_api():
    start_technology_monitor()
    devices = [technology_public_device(row) for row in get_technology_devices() if row.get("tipo") != "INTERNET"]
    return jsonify({"devices": devices, "scanSubnets": network_scan_subnets(devices),
                    "scanAvailable": not CLOUD_READ_ONLY and can_access(current_user_or_logout(), "tecnologia", "rede_scan")})


@app.route("/apps/tecnologia/api/network/scan", methods=["POST"])
@login_required
def tecnologia_network_scan_api():
    if CLOUD_READ_ONLY:
        return jsonify({"erro": "Varredura indisponivel no ambiente somente leitura."}), 403
    if not can_access(current_user_or_logout(), "tecnologia", "rede_scan"):
        return jsonify({"erro": "varredura de rede nao liberada para este usuario"}), 403
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("subnet"), str):
        return jsonify({"erro": "Informe a rede para verificar."}), 400
    if not _technology_scan_lock.acquire(blocking=False):
        return jsonify({"erro": "Uma varredura esta em andamento. Aguarde e tente novamente."}), 409
    try:
        rows = get_technology_devices()
        devices = [technology_public_device(row) for row in rows if row.get("tipo") != "INTERNET"]
        found = scan_unregistered_network(payload["subnet"], devices)
        return jsonify({"devices": found, "subnet": payload["subnet"],
                        "checkedAt": dt.datetime.now(dt.UTC).isoformat()})
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400
    finally:
        _technology_scan_lock.release()


@app.route("/apps/tecnologia/api/network/<int:device_id>")
@login_required
def tecnologia_network_device_api(device_id):
    now = dt.datetime.now(dt.UTC)
    start = now.astimezone(TECHNOLOGY_LOCAL_TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT id FROM tecnologia_dispositivos WHERE id=%s AND tipo <> 'INTERNET'", (device_id,))
        if not cur.fetchone():
            return jsonify({"erro": "equipamento nao encontrado"}), 404
        cur.execute("""
            SELECT verificado_em, detalhes FROM tecnologia_metricas
            WHERE dispositivo_id=%s AND verificado_em >= %s AND verificado_em <= %s
            ORDER BY verificado_em, id
        """, (device_id, start.astimezone(dt.UTC).replace(tzinfo=None), now.replace(tzinfo=None)))
        usage = technology_network_day_usage(cur.fetchall(), now)
    finally:
        cur.close()
        conn.close()
    return jsonify(usage)


@app.route("/apps/tecnologia/api/overview")
@login_required
def tecnologia_overview_api():
    start_technology_monitor()
    devices = [technology_public_device(row) for row in get_technology_devices()]
    speed = get_latest_technology_speed()
    alert_config = get_technology_alert_config()
    return jsonify({
        "devices": devices,
        "speed": speed,
        "emailAlerts": get_technology_alert_status(),
        "alertConfiguration": alert_config,
        "linkUsage": technology_link_usage_snapshot(devices, config=alert_config),
        "diagnosis": build_network_diagnosis(devices, speed),
        "monitorIntervalSeconds": max(15, int(os.environ.get("TECH_MONITOR_INTERVAL_SECONDS", "60"))),
        "speedIntervalSeconds": max(300, int(os.environ.get("TECH_SPEED_INTERVAL_SECONDS", "1800"))),
        "subnet": "192.168.200.0/24",
    })


@app.route("/apps/tecnologia/api/alerts/config", methods=["GET", "PUT"])
@login_required
def tecnologia_alert_config_api():
    if request.method == "PUT":
        denied = technology_admin_or_error()
        if denied:
            return denied
        try:
            config = save_technology_alert_config(request.get_json(silent=True) or {})
        except ValueError as exc:
            return jsonify({"erro": str(exc)}), 400
    else:
        config = get_technology_alert_config()
    devices = [technology_public_device(row) for row in get_technology_devices()]
    return jsonify({
        "configuration": config,
        "linkUsage": technology_link_usage_snapshot(devices, config=config),
    })


@app.route("/apps/tecnologia/api/alerts/test-email", methods=["POST"])
@login_required
def tecnologia_alert_test_email_api():
    denied = technology_admin_or_error()
    if denied:
        return denied
    now = dt.datetime.now()
    try:
        recipient = send_technology_email(
            "[NanotechSoft] Teste dos alertas de Tecnologia",
            "\n".join([
                "Monitoramento de Tecnologia - NanotechSoft",
                f"Data: {now.strftime('%d/%m/%Y %H:%M:%S')}",
                "",
                "Este é um teste da configuração de e-mail.",
                "Consulte Configuração no módulo Tecnologia para definir quais eventos este ambiente envia.",
            ]),
        )
    except Exception as exc:
        return jsonify({"erro": f"Não foi possível enviar: {technology_smtp_error_message(exc)}"}), 400
    try:
        technology_clear_email_errors()
    except Exception as exc:
        print(f"[tecnologia] e-mail de teste enviado, mas a falha antiga não foi limpa: {type(exc).__name__}", file=sys.stderr)
    return jsonify({"ok": True, "recipient": recipient})


@app.route("/apps/tecnologia/api/probe", methods=["POST"])
@login_required
def tecnologia_probe_api():
    payload = request.get_json(silent=True) or {}
    ids = payload.get("deviceIds") or []
    if not isinstance(ids, list):
        return jsonify({"erro": "a lista de equipamentos é inválida"}), 400
    try:
        results = collect_technology_metrics(ids)
    except (TypeError, ValueError):
        return jsonify({"erro": "a lista de equipamentos é inválida"}), 400
    devices = [technology_public_device(row) for row in get_technology_devices()]
    speed = get_latest_technology_speed()
    return jsonify({"results": results, "devices": devices, "speed": speed, "diagnosis": build_network_diagnosis(devices, speed)})


@app.route("/apps/tecnologia/api/speed-test", methods=["POST"])
@login_required
def tecnologia_speed_test_api():
    try:
        speed = collect_technology_speed(force=True)
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400
    devices = [technology_public_device(row) for row in get_technology_devices()]
    return jsonify({"speed": speed, "diagnosis": build_network_diagnosis(devices, speed)})


@app.route("/apps/tecnologia/api/speed-history")
@login_required
def tecnologia_speed_history_api():
    try:
        hours = min(2160, max(1, int(request.args.get("hours") or 168)))
    except (TypeError, ValueError):
        return jsonify({"erro": "período inválido"}), 400
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cutoff = technology_utc_cutoff(hours)
    cur.execute(
        """
        SELECT id, dispositivo_id, verificado_em, status, download_mbps,
               upload_mbps, latencia_ms, mensagem
        FROM tecnologia_velocidade
        WHERE verificado_em >= %s
        ORDER BY verificado_em ASC, id ASC LIMIT 3000
        """,
        (cutoff,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify({"metrics": [technology_public_speed(row) for row in rows]})


@app.route("/apps/tecnologia/api/history")
@login_required
def tecnologia_history_api():
    try:
        device_id = int(request.args.get("deviceId") or 0)
        hours = min(720, max(1, int(request.args.get("hours") or 24)))
    except (TypeError, ValueError):
        return jsonify({"erro": "filtro de histórico inválido"}), 400
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cutoff = technology_utc_cutoff(hours)
    cur.execute(
        """
        SELECT id, dispositivo_id, verificado_em, status, latencia_ms,
               perda_pct, jitter_ms, servico_ok, mensagem, detalhes
        FROM tecnologia_metricas
        WHERE dispositivo_id=%s AND verificado_em >= %s
        ORDER BY verificado_em ASC, id ASC
        LIMIT 3000
        """,
        (device_id, cutoff),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify({"metrics": [
        {
            "id": int(row["id"]),
            "deviceId": int(row["dispositivo_id"]),
            "checkedAt": technology_db_timestamp_iso(row["verificado_em"]),
            "status": row["status"],
            "latencyMs": float(row["latencia_ms"]) if row.get("latencia_ms") is not None else None,
            "packetLossPct": float(row.get("perda_pct") or 0),
            "jitterMs": float(row["jitter_ms"]) if row.get("jitter_ms") is not None else None,
            "serviceOk": None if row.get("servico_ok") is None else bool(row.get("servico_ok")),
            "message": row.get("mensagem") or "",
            "telemetry": (technology_json_value(row.get("detalhes")).get("telemetry")),
        }
        for row in rows
    ]})


@app.route("/apps/tecnologia/api/link-usage-history")
@login_required
def tecnologia_link_usage_history_api():
    try:
        hours = min(2160, max(1, int(request.args.get("hours") or 168)))
    except (TypeError, ValueError):
        return jsonify({"erro": "período inválido"}), 400
    bucket_minutes = technology_link_history_bucket_minutes(hours)
    bucket_seconds = bucket_minutes * 60
    cutoff = technology_utc_cutoff(hours)
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT d.id AS device_id, d.nome, d.host,
               FROM_UNIXTIME(FLOOR(UNIX_TIMESTAMP(m.verificado_em) / %s) * %s) AS bucket_at,
               AVG(CASE WHEN JSON_EXTRACT(m.detalhes, '$.telemetry.downloadMbps') IS NOT NULL
                   THEN CAST(JSON_UNQUOTE(JSON_EXTRACT(m.detalhes, '$.telemetry.downloadMbps')) AS DECIMAL(20,6)) END) AS download_mbps,
               AVG(CASE WHEN JSON_EXTRACT(m.detalhes, '$.telemetry.uploadMbps') IS NOT NULL
                   THEN CAST(JSON_UNQUOTE(JSON_EXTRACT(m.detalhes, '$.telemetry.uploadMbps')) AS DECIMAL(20,6)) END) AS upload_mbps,
               MAX(CASE WHEN JSON_EXTRACT(m.detalhes, '$.telemetry.downloadMbps') IS NOT NULL
                   THEN CAST(JSON_UNQUOTE(JSON_EXTRACT(m.detalhes, '$.telemetry.downloadMbps')) AS DECIMAL(20,6)) END) AS download_peak_mbps,
               MAX(CASE WHEN JSON_EXTRACT(m.detalhes, '$.telemetry.uploadMbps') IS NOT NULL
                   THEN CAST(JSON_UNQUOTE(JSON_EXTRACT(m.detalhes, '$.telemetry.uploadMbps')) AS DECIMAL(20,6)) END) AS upload_peak_mbps,
               COUNT(*) AS sample_count
        FROM tecnologia_metricas m
        JOIN tecnologia_dispositivos d ON d.id=m.dispositivo_id
        WHERE m.verificado_em >= %s
          AND d.tipo NOT IN ('INTERNET', 'ROTEADOR')
          AND (JSON_EXTRACT(m.detalhes, '$.telemetry.downloadMbps') IS NOT NULL
               OR JSON_EXTRACT(m.detalhes, '$.telemetry.uploadMbps') IS NOT NULL)
        GROUP BY d.id, d.nome, d.host, bucket_at
        ORDER BY bucket_at ASC, d.nome ASC
        """,
        (bucket_seconds, bucket_seconds, cutoff),
    )
    rows = cur.fetchall()
    cur.execute(
        """
        SELECT FROM_UNIXTIME(FLOOR(UNIX_TIMESTAMP(verificado_em) / %s) * %s) AS bucket_at,
               AVG(download_mbps) AS download_mbps,
               AVG(upload_mbps) AS upload_mbps
        FROM tecnologia_velocidade
        WHERE verificado_em >= %s AND status='OK'
        GROUP BY bucket_at
        ORDER BY bucket_at ASC
        """,
        (bucket_seconds, bucket_seconds, cutoff),
    )
    speed_rows = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify(technology_link_usage_history_report(
        rows, speed_rows, get_technology_alert_config(), hours, bucket_minutes,
    ))


@app.route("/apps/tecnologia/api/devices/<int:device_id>/print-usage")
@login_required
def tecnologia_printer_usage_api(device_id):
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT id, nome, tipo FROM tecnologia_dispositivos WHERE id=%s LIMIT 1",
        (device_id,),
    )
    device = cur.fetchone()
    if not device:
        cur.close()
        conn.close()
        return jsonify({"erro": "equipamento não encontrado"}), 404
    if device.get("tipo") != "IMPRESSORA":
        cur.close()
        conn.close()
        return jsonify({"erro": "o equipamento selecionado não é uma impressora"}), 400

    local_now, week_start_utc = technology_printer_week_start()
    history_start_utc = week_start_utc - dt.timedelta(weeks=3)
    cur.execute(
        """
        SELECT verificado_em, detalhes
        FROM tecnologia_metricas
        WHERE dispositivo_id=%s
          AND verificado_em < %s
          AND JSON_EXTRACT(detalhes, '$.telemetry.pageCount') IS NOT NULL
        ORDER BY verificado_em DESC, id DESC
        LIMIT 1
        """,
        (device_id, history_start_utc),
    )
    baseline = cur.fetchone()
    cur.execute(
        """
        SELECT verificado_em, detalhes
        FROM tecnologia_metricas
        WHERE dispositivo_id=%s
          AND verificado_em >= %s
          AND JSON_EXTRACT(detalhes, '$.telemetry.pageCount') IS NOT NULL
        ORDER BY verificado_em ASC, id ASC
        LIMIT 15000
        """,
        (device_id, history_start_utc),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    if baseline:
        rows.insert(0, baseline)
    return jsonify(technology_printer_page_usage(rows, now=local_now))


@app.route("/apps/tecnologia/api/devices", methods=["POST"])
@login_required
def tecnologia_create_device_api():
    denied = technology_admin_or_error()
    if denied:
        return denied
    payload = request.get_json(silent=True) or {}
    payload.pop("preserveSnmpCommunity", None)
    try:
        data = normalize_device_payload(payload)
    except (TypeError, ValueError) as exc:
        return jsonify({"erro": str(exc)}), 400
    existing_rows = get_technology_devices()
    conflict = technology_device_address_conflict(data, existing_rows)
    if conflict:
        host, registered = conflict
        return jsonify({
            "erro": f"o endereço {host} já pertence a {registered.get('nome') or registered.get('host')}"
        }), 409
    identity_name = str(payload.get("identityName") or "").strip()
    if identity_name:
        registered = technology_registered_device_match(
            technology_registered_device_index(existing_rows), identity_name=identity_name
        )
        if registered:
            return jsonify({
                "erro": f"a identidade {identity_name} já pertence a {registered.get('nome') or registered.get('host')}"
            }), 409
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO tecnologia_dispositivos
                (nome, tipo, host, enderecos_adicionais, porta, sonda, localizacao, observacoes,
                 critico, ativo, latencia_alerta_ms, perda_alerta_pct,
                 download_alerta_mbps, upload_alerta_mbps, cpu_alerta_pct,
                 memoria_alerta_pct, disco_alerta_pct, trafego_alerta_mbps,
                 snmp_community, snmp_port, agente_porta, agente_path,
                 interfaces_internet, interfaces_rede_interna)
            VALUES (%(nome)s, %(tipo)s, %(host)s, %(enderecos_adicionais)s, %(porta)s, %(sonda)s,
                    %(localizacao)s, %(observacoes)s, %(critico)s, %(ativo)s,
                    %(latencia_alerta_ms)s, %(perda_alerta_pct)s,
                    %(download_alerta_mbps)s, %(upload_alerta_mbps)s,
                    %(cpu_alerta_pct)s, %(memoria_alerta_pct)s,
                    %(disco_alerta_pct)s, %(trafego_alerta_mbps)s,
                    %(snmp_community)s, %(snmp_port)s, %(agente_porta)s, %(agente_path)s,
                    %(interfaces_internet)s, %(interfaces_rede_interna)s)
            """,
            data,
        )
        device_id = int(cur.lastrowid)
        conn.commit()
    except mysql.connector.IntegrityError:
        conn.rollback()
        cur.close()
        conn.close()
        return jsonify({"erro": "este host e porta já estão cadastrados"}), 409
    cur.close()
    conn.close()
    warning = ""
    if data.get("ativo"):
        try:
            collect_technology_metrics([device_id])
        except Exception as exc:
            app.logger.warning("Primeira coleta do equipamento %s falhou: %s", device_id, type(exc).__name__)
            warning = "Equipamento salvo; a primeira coleta ficou pendente para o monitor automatico."
        start_technology_monitor()
    return jsonify({"id": device_id, "warning": warning}), 201


@app.route("/apps/tecnologia/api/devices/<int:device_id>", methods=["PUT", "DELETE"])
@login_required
def tecnologia_device_api(device_id):
    denied = technology_admin_or_error()
    if denied:
        return denied
    conn = get_conn()
    cur = conn.cursor()
    if request.method == "DELETE":
        cur.execute("DELETE FROM tecnologia_dispositivos WHERE id=%s", (device_id,))
        changed = cur.rowcount
        conn.commit()
        cur.close()
        conn.close()
        return ("", 204) if changed else (jsonify({"erro": "equipamento não encontrado"}), 404)
    payload = request.get_json(silent=True) or {}
    cur.execute("SELECT snmp_community FROM tecnologia_dispositivos WHERE id=%s", (device_id,))
    existing = cur.fetchone()
    if not existing:
        cur.close()
        conn.close()
        return jsonify({"erro": "equipamento não encontrado"}), 404
    existing_community = str(existing[0] or "")
    if not str(payload.get("snmpCommunity") or "").strip() and existing_community:
        payload["preserveSnmpCommunity"] = True
    try:
        data = normalize_device_payload(payload)
    except (TypeError, ValueError) as exc:
        cur.close()
        conn.close()
        return jsonify({"erro": str(exc)}), 400
    if not data.get("snmp_community") and existing_community:
        data["snmp_community"] = existing_community
    data["id"] = device_id
    conflict = technology_device_address_conflict(
        data, get_technology_devices(), exclude_device_id=device_id
    )
    if conflict:
        host, registered = conflict
        cur.close()
        conn.close()
        return jsonify({
            "erro": f"o endereço {host} já pertence a {registered.get('nome') or registered.get('host')}"
        }), 409
    try:
        cur.execute(
            """
            UPDATE tecnologia_dispositivos
            SET nome=%(nome)s, tipo=%(tipo)s, host=%(host)s,
                enderecos_adicionais=%(enderecos_adicionais)s, porta=%(porta)s,
                sonda=%(sonda)s, localizacao=%(localizacao)s,
                observacoes=%(observacoes)s, critico=%(critico)s,
                ativo=%(ativo)s, latencia_alerta_ms=%(latencia_alerta_ms)s,
                perda_alerta_pct=%(perda_alerta_pct)s,
                download_alerta_mbps=%(download_alerta_mbps)s,
                upload_alerta_mbps=%(upload_alerta_mbps)s,
                cpu_alerta_pct=%(cpu_alerta_pct)s,
                memoria_alerta_pct=%(memoria_alerta_pct)s,
                disco_alerta_pct=%(disco_alerta_pct)s,
                trafego_alerta_mbps=%(trafego_alerta_mbps)s,
                snmp_community=%(snmp_community)s, snmp_port=%(snmp_port)s,
                agente_porta=%(agente_porta)s, agente_path=%(agente_path)s,
                interfaces_internet=%(interfaces_internet)s,
                interfaces_rede_interna=%(interfaces_rede_interna)s
            WHERE id=%(id)s
            """,
            data,
        )
        changed = cur.rowcount
        conn.commit()
    except mysql.connector.IntegrityError:
        conn.rollback()
        cur.close()
        conn.close()
        return jsonify({"erro": "este host e porta já estão cadastrados"}), 409
    cur.close()
    conn.close()
    return jsonify({"ok": True, "changed": bool(changed)})


@app.route("/apps/tecnologia/api/discover-printers", methods=["POST"])
@login_required
def tecnologia_discover_printers_api():
    denied = technology_admin_or_error()
    if denied:
        return denied
    payload = request.get_json(silent=True) or {}
    try:
        discovered = discover_printers(payload.get("subnet") or "192.168.200.0/24")
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400
    existing = technology_registered_device_hosts(get_technology_devices())
    available = []
    ignored = []
    for item in discovered:
        registered_name = existing.get(item["host"])
        if registered_name:
            ignored.append({"host": item["host"], "registeredName": registered_name})
        else:
            available.append(item)
    return jsonify({
        "devices": available,
        "ignoredRegistered": len(ignored),
        "ignoredDevices": ignored,
    })


@app.route("/apps/tecnologia/api/discover-computers", methods=["POST"])
@login_required
def tecnologia_discover_computers_api():
    denied = technology_admin_or_error()
    if denied:
        return denied
    payload = request.get_json(silent=True) or {}
    try:
        discovered = discover_computers(payload.get("subnet") or "192.168.200.0/24")
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400
    existing = technology_registered_device_index(get_technology_devices())
    for item in discovered:
        registered = technology_registered_device_match(
            existing, host=item.get("host"), identity_name=item.get("name")
        )
        item["registered"] = bool(registered)
        item["registeredName"] = registered.get("nome") if registered else ""
        item["registeredType"] = registered.get("tipo") if registered else ""
    return jsonify({"devices": discovered})


@app.route("/apps/tecnologia")
@login_required
def tecnologia_static_root():
    start_technology_monitor()
    return static_app_response("tecnologia")


@app.route("/apps/tecnologia/original")
@login_required
def tecnologia_original_root():
    return integrated_app_redirect("tecnologia")


@app.route("/apps/tecnologia/original/<path:subpath>")
@login_required
def tecnologia_original_static(subpath):
    return integrated_app_redirect("tecnologia", subpath)


@app.route("/apps/tecnologia/<path:subpath>")
@login_required
def tecnologia_static(subpath):
    return static_app_response("tecnologia", subpath)


# ---------------------------------------------------------------------------
# Integracao do app Financeiro
# ---------------------------------------------------------------------------
ACCOUNTING_CLASSIFICATIONS = {
    "ATIVO": "Ativo",
    "PASSIVO": "Passivo",
    "PATRIMONIO_LIQUIDO": "Patrimônio líquido",
    "RECEITA": "Receita",
    "CUSTO": "Custo",
    "DESPESA": "Despesa",
    "COMPENSACAO": "Compensação",
}
ACCOUNTING_NATURES = {"DEVEDORA": "Devedora", "CREDORA": "Credora"}
ACCOUNTING_ENTITY_LABELS = {
    ("financeiro", "conta"): "Conta financeira",
    ("financeiro", "categoria"): "Categoria financeira",
    ("financeiro", "favorecido"): "Favorecido",
    ("riob", "estoque_grupo"): "Grupo de estoque",
    ("riob", "estoque_produto"): "Produto de estoque",
    ("riob", "fornecedor"): "Fornecedor",
}


def accounting_text(value, limit):
    return str(value or "").strip()[:limit]


def accounting_plan_rows():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT p.*, u.nome AS atualizado_por_nome
        FROM contabil_plano_contas p
        LEFT JOIN usuarios u ON u.id=p.atualizado_por_id
        ORDER BY p.codigo, p.nome, p.id
        """
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    by_id = {str(row["id"]): row for row in rows}

    def level(row):
        current = row
        seen = set()
        result = 1
        while current.get("conta_pai_id") and current["conta_pai_id"] not in seen:
            seen.add(current["conta_pai_id"])
            current = by_id.get(str(current["conta_pai_id"])) or {}
            if not current:
                break
            result += 1
        return result

    return [{
        "id": str(row["id"]),
        "code": row.get("codigo") or "",
        "name": row.get("nome") or "",
        "classification": row.get("classificacao") or "",
        "nature": row.get("natureza") or "",
        "parentId": str(row.get("conta_pai_id") or ""),
        "analytical": bool(row.get("analitica")),
        "active": bool(row.get("ativo")),
        "description": row.get("descricao") or "",
        "level": level(row),
        "updatedBy": row.get("atualizado_por_nome") or "",
        "updatedAt": row.get("atualizado_em").isoformat() if row.get("atualizado_em") else "",
    } for row in rows]


def accounting_registry_catalog():
    state = get_finance_state()
    rows = []
    warnings = []

    def add(app_key, entity_type, entity_id, name, detail=""):
        entity_id = accounting_text(entity_id, 120)
        if not entity_id:
            return
        rows.append({
            "appKey": app_key,
            "entityType": entity_type,
            "entityTypeLabel": ACCOUNTING_ENTITY_LABELS[(app_key, entity_type)],
            "entityId": entity_id,
            "name": accounting_text(name, 255) or f"Cadastro {entity_id}",
            "detail": accounting_text(detail, 255),
        })

    for item in state.get("contas", []):
        add("financeiro", "conta", item.get("id"), item.get("nome"), item.get("moeda") or "BRL")
    for item in state.get("categorias", []):
        add("financeiro", "categoria", item.get("id"), item.get("nome"), item.get("tipo"))
    for item in state.get("favorecidos", []):
        add("financeiro", "favorecido", item.get("id"), item.get("nome"), item.get("bankName"))

    schema = accounting_text(os.environ.get("RIOB_DB_NAME") or "riobranco", 160)
    if not re.fullmatch(r"[A-Za-z0-9_]+", schema):
        warnings.append("O banco do Estoque não está configurado com um nome válido.")
        return rows, warnings

    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    queries = (
        (
            "estoque_grupo",
            f"SELECT id, nome, codigo AS detalhe FROM `{schema}`.estoque_grupos WHERE ativo=1 ORDER BY ordem, nome",
        ),
        (
            "estoque_produto",
            f"SELECT id, nome_produto AS nome, CONCAT(COALESCE(grupo_estoque,''), CASE WHEN COALESCE(unidade,'')='' THEN '' ELSE CONCAT(' · ', unidade) END) AS detalhe FROM `{schema}`.estoque_produtos WHERE ativo=1 ORDER BY nome_produto, id",
        ),
        (
            "fornecedor",
            f"SELECT id, nome, COALESCE(cnpj, categoria, '') AS detalhe FROM `{schema}`.gestor_email_fornecedores WHERE COALESCE(ativo,1)=1 ORDER BY nome, id",
        ),
    )
    for entity_type, sql in queries:
        try:
            cur.execute(sql)
            for item in cur.fetchall():
                add("riob", entity_type, item.get("id"), item.get("nome"), item.get("detalhe"))
        except mysql.connector.Error:
            warnings.append(f"Não foi possível carregar {ACCOUNTING_ENTITY_LABELS[('riob', entity_type)].lower()} do Estoque.")
    cur.close()
    conn.close()
    rows.sort(key=lambda item: (item["appKey"], item["entityTypeLabel"], item["name"].casefold(), item["entityId"]))
    return rows, warnings


def accounting_snapshot():
    accounts = accounting_plan_rows()
    registries, warnings = accounting_registry_catalog()
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT v.app_key, v.entidade_tipo, v.entidade_id, v.conta_contabil_id,
               u.nome AS atualizado_por_nome, v.atualizado_em
        FROM contabil_vinculos v
        LEFT JOIN usuarios u ON u.id=v.atualizado_por_id
        """
    )
    bindings = {
        (row["app_key"], row["entidade_tipo"], str(row["entidade_id"])): row
        for row in cur.fetchall()
    }
    cur.close()
    conn.close()
    linked = 0
    for item in registries:
        binding = bindings.get((item["appKey"], item["entityType"], item["entityId"]))
        item["accountId"] = str(binding.get("conta_contabil_id") or "") if binding else ""
        item["updatedBy"] = binding.get("atualizado_por_nome") or "" if binding else ""
        item["updatedAt"] = binding["atualizado_em"].isoformat() if binding and binding.get("atualizado_em") else ""
        if item["accountId"]:
            linked += 1
    return {
        "accounts": accounts,
        "registries": registries,
        "summary": {"total": len(registries), "linked": linked, "pending": len(registries) - linked},
        "warnings": warnings,
        "classifications": [{"value": key, "label": value} for key, value in ACCOUNTING_CLASSIFICATIONS.items()],
        "natures": [{"value": key, "label": value} for key, value in ACCOUNTING_NATURES.items()],
    }


def normalize_accounting_account(data):
    result = {
        "code": accounting_text(data.get("code"), 60),
        "name": accounting_text(data.get("name"), 180),
        "classification": accounting_text(data.get("classification"), 30).upper(),
        "nature": accounting_text(data.get("nature"), 10).upper(),
        "parentId": accounting_text(data.get("parentId"), 40),
        "analytical": bool(data.get("analytical", True)),
        "active": bool(data.get("active", True)),
        "description": accounting_text(data.get("description"), 500),
    }
    if not result["code"] or not result["name"]:
        raise ValueError("Informe o código e o nome da conta contábil.")
    if result["classification"] not in ACCOUNTING_CLASSIFICATIONS:
        raise ValueError("Classificação contábil inválida.")
    if result["nature"] not in ACCOUNTING_NATURES:
        raise ValueError("Natureza contábil inválida.")
    return result


def validate_accounting_parent(accounts, account_id, parent_id):
    if not parent_id:
        return
    by_id = {item["id"]: item for item in accounts}
    if parent_id not in by_id:
        raise ValueError("A conta pai selecionada não existe.")
    if account_id and parent_id == account_id:
        raise ValueError("Uma conta não pode ser pai dela mesma.")
    current = by_id.get(parent_id)
    seen = set()
    while current and current.get("parentId") and current["id"] not in seen:
        seen.add(current["id"])
        if current["parentId"] == account_id:
            raise ValueError("A conta pai criaria um ciclo no plano de contas.")
        current = by_id.get(current["parentId"])


def accounting_access_allowed(usuario):
    return "*" in allowed_resources_for_app(usuario, "financeiro") or "contabilidade" in allowed_resources_for_app(usuario, "financeiro")


@app.route("/apps/financeiro/api/accounting", methods=["GET"])
@login_required
def financeiro_accounting_api():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario) or not accounting_access_allowed(usuario):
        return jsonify({"error": "Acesso ao plano de contas não liberado."}), 403
    return jsonify({"ok": True, **accounting_snapshot()})


@app.route("/apps/financeiro/api/accounting/accounts", methods=["POST"])
@login_required
def financeiro_accounting_accounts_api():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario) or not accounting_access_allowed(usuario):
        return jsonify({"error": "Acesso ao plano de contas não liberado."}), 403
    try:
        data = normalize_accounting_account(request.get_json(silent=True) or {})
        validate_accounting_parent(accounting_plan_rows(), "", data["parentId"])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    account_id = "pc_" + secrets.token_hex(16)
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO contabil_plano_contas
                (id, codigo, nome, classificacao, natureza, conta_pai_id, analitica,
                 ativo, descricao, criado_por_id, atualizado_por_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (account_id, data["code"], data["name"], data["classification"], data["nature"],
             data["parentId"] or None, int(data["analytical"]), int(data["active"]),
             data["description"], int(usuario["id"]), int(usuario["id"])),
        )
        conn.commit()
    except mysql.connector.IntegrityError:
        conn.rollback()
        return jsonify({"error": "Já existe uma conta com este código."}), 409
    finally:
        cur.close()
        conn.close()
    return jsonify({"ok": True, "accountId": account_id, **accounting_snapshot()}), 201


@app.route("/apps/financeiro/api/accounting/accounts/<account_id>", methods=["PUT", "DELETE"])
@login_required
def financeiro_accounting_account_api(account_id):
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario) or not accounting_access_allowed(usuario):
        return jsonify({"error": "Acesso ao plano de contas não liberado."}), 403
    account_id = accounting_text(account_id, 40)
    accounts = accounting_plan_rows()
    if not any(item["id"] == account_id for item in accounts):
        return jsonify({"error": "Conta contábil não encontrada."}), 404
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    if request.method == "DELETE":
        cur.execute("SELECT COUNT(*) AS total FROM contabil_plano_contas WHERE conta_pai_id=%s", (account_id,))
        children = int((cur.fetchone() or {}).get("total") or 0)
        cur.execute("SELECT COUNT(*) AS total FROM contabil_vinculos WHERE conta_contabil_id=%s", (account_id,))
        bindings = int((cur.fetchone() or {}).get("total") or 0)
        if children or bindings:
            cur.close()
            conn.close()
            return jsonify({"error": "A conta possui contas filhas ou cadastros vinculados. Inative-a ou remova os vínculos primeiro."}), 409
        cur.execute("DELETE FROM contabil_plano_contas WHERE id=%s", (account_id,))
        conn.commit()
        cur.close()
        conn.close()
        return jsonify({"ok": True, **accounting_snapshot()})
    try:
        data = normalize_accounting_account(request.get_json(silent=True) or {})
        validate_accounting_parent(accounts, account_id, data["parentId"])
        cur.execute(
            """
            UPDATE contabil_plano_contas
            SET codigo=%s, nome=%s, classificacao=%s, natureza=%s, conta_pai_id=%s,
                analitica=%s, ativo=%s, descricao=%s, atualizado_por_id=%s
            WHERE id=%s
            """,
            (data["code"], data["name"], data["classification"], data["nature"],
             data["parentId"] or None, int(data["analytical"]), int(data["active"]),
             data["description"], int(usuario["id"]), account_id),
        )
        conn.commit()
    except ValueError as exc:
        conn.rollback()
        return jsonify({"error": str(exc)}), 400
    except mysql.connector.IntegrityError:
        conn.rollback()
        return jsonify({"error": "Já existe uma conta com este código."}), 409
    finally:
        cur.close()
        conn.close()
    return jsonify({"ok": True, **accounting_snapshot()})


@app.route("/apps/financeiro/api/accounting/bindings", methods=["PUT"])
@login_required
def financeiro_accounting_bindings_api():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario) or not accounting_access_allowed(usuario):
        return jsonify({"error": "Acesso ao plano de contas não liberado."}), 403
    payload = request.get_json(silent=True) or {}
    requested = payload.get("bindings")
    if not isinstance(requested, list):
        requested = [payload]
    if not requested or len(requested) > 1000:
        return jsonify({"error": "Envie de 1 a 1000 vínculos por vez."}), 400
    registries, _warnings = accounting_registry_catalog()
    registry_keys = {(item["appKey"], item["entityType"], item["entityId"]) for item in registries}
    accounts = {item["id"]: item for item in accounting_plan_rows()}
    normalized = []
    for item in requested:
        key = (
            accounting_text(item.get("appKey"), 40),
            accounting_text(item.get("entityType"), 60),
            accounting_text(item.get("entityId"), 120),
        )
        account_id = accounting_text(item.get("accountId"), 40)
        if key not in registry_keys:
            return jsonify({"error": "Um dos cadastros selecionados não existe mais."}), 409
        if account_id:
            account = accounts.get(account_id)
            if not account or not account["active"] or not account["analytical"]:
                return jsonify({"error": "Selecione uma conta analítica e ativa para o vínculo."}), 400
        normalized.append((*key, account_id))
    conn = get_conn()
    cur = conn.cursor()
    try:
        for app_key, entity_type, entity_id, account_id in normalized:
            if not account_id:
                cur.execute(
                    "DELETE FROM contabil_vinculos WHERE app_key=%s AND entidade_tipo=%s AND entidade_id=%s",
                    (app_key, entity_type, entity_id),
                )
                continue
            cur.execute(
                """
                INSERT INTO contabil_vinculos
                    (app_key, entidade_tipo, entidade_id, conta_contabil_id, atualizado_por_id)
                VALUES (%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE conta_contabil_id=VALUES(conta_contabil_id),
                    atualizado_por_id=VALUES(atualizado_por_id)
                """,
                (app_key, entity_type, entity_id, account_id, int(usuario["id"])),
            )
        conn.commit()
    except mysql.connector.Error:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()
    return jsonify({"ok": True, **accounting_snapshot()})


def default_finance_state():
    return {
        "contas": [
            {"id": "conta_principal", "nome": "Conta principal", "moeda": "BRL", "saldoInicial": 0}
        ],
        "categorias": [
            {"id": "cat_alimentacao", "nome": "Alimentação", "tipo": "DESPESA"},
            {"id": "cat_transporte", "nome": "Transporte", "tipo": "DESPESA"},
            {"id": "cat_moradia", "nome": "Moradia", "tipo": "DESPESA"},
            {"id": "cat_salario", "nome": "Salário", "tipo": "RECEITA"},
            {"id": "cat_outros", "nome": "Outros", "tipo": "DESPESA"},
        ],
        "lancamentos": [],
        "imports": [],
        "reconciliations": [],
        "ignoredBankTransactions": [],
        "favorecidos": [],
        "titulos": [],
        "compras": [],
        "config": {"tolDias": 3, "tolValor": 0.5, "scoreMin": 60},
    }


def normalize_finance_state(data):
    state = default_finance_state()
    if isinstance(data, dict):
        for collection in FINANCEIRO_COLLECTIONS:
            value = data.get(collection)
            state[collection] = value if isinstance(value, list) else []
        config = data.get("config")
        if isinstance(config, dict):
            state["config"].update(config)
    return state


def finance_state_revision(state):
    canonical = json.dumps(
        state,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def record_id(collection, item, fallback_index):
    if isinstance(item, dict):
        for key in ("id", "bankTxId", "lancId"):
            if item.get(key):
                return str(item[key])
    return f"{collection}_{fallback_index}"


def get_finance_state():
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    state = {
        "contas": [],
        "categorias": [],
        "lancamentos": [],
        "imports": [],
        "reconciliations": [],
        "ignoredBankTransactions": [],
        "favorecidos": [],
        "titulos": [],
        "compras": [],
        "config": {"tolDias": 3, "tolValor": 0.5, "scoreMin": 60},
    }
    cur.execute("SELECT payload FROM financeiro_config WHERE id=1")
    row = cur.fetchone()
    if row and row.get("payload"):
        payload = row["payload"]
        state["config"] = json.loads(payload) if isinstance(payload, str) else payload
    cur.execute("SELECT colecao, payload FROM financeiro_registros ORDER BY id")
    for row in cur.fetchall():
        collection = row["colecao"]
        if collection not in state:
            continue
        payload = row["payload"]
        state[collection].append(json.loads(payload) if isinstance(payload, str) else payload)
    cur.close()
    conn.close()
    if not any(state[collection] for collection in FINANCEIRO_COLLECTIONS):
        return default_finance_state()
    return normalize_finance_state(state)


def save_finance_state(data):
    state = normalize_finance_state(data)
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM financeiro_registros")
    for collection in FINANCEIRO_COLLECTIONS:
        for index, item in enumerate(state[collection]):
            cur.execute(
                """
                INSERT INTO financeiro_registros (colecao, registro_id, payload)
                VALUES (%s, %s, %s)
                """,
                (collection, record_id(collection, item, index), json.dumps(item, ensure_ascii=False)),
            )
    cur.execute(
        """
        INSERT INTO financeiro_config (id, payload)
        VALUES (1, %s)
        ON DUPLICATE KEY UPDATE payload=VALUES(payload)
        """,
        (json.dumps(state["config"], ensure_ascii=False),),
    )
    conn.commit()
    cur.close()
    conn.close()
    return state


def finance_view_from_request():
    view = (request.args.get("view") or "dashboard").strip()
    return view if view in FINANCEIRO_VIEWS else "dashboard"


def set_finance_initial_view(markup, active_view):
    def replace(match):
        classes = match.group(1).split()
        view = match.group(2)
        classes = [item for item in classes if item != "hidden"]
        if view != active_view:
            classes.append("hidden")
        return f'<section class="{" ".join(classes)}" id="view-{view}">'

    return re.sub(
        r'<section class="([^"]*\bview\b[^"]*)" id="view-([^"]+)">',
        replace,
        markup,
        flags=re.I,
    )


def extract_finance_content(active_view="dashboard"):
    source = (FINANCEIRO_DIR / "source.html").read_text(encoding="utf-8", errors="replace")
    source = set_finance_initial_view(source, active_view)
    main = re.search(r'<main class="container">(.*?)</main>', source, flags=re.I | re.S)
    footer = re.search(r'<footer class="footer">(.*?)</footer>', source, flags=re.I | re.S)
    app_js_version = (FINANCEIRO_STATIC_DIR / "app.js").stat().st_mtime_ns
    parts = [
        '<div class="financeiro-app">',
        f'<main class="container">{main.group(1)}</main>' if main else source,
        f'<footer class="footer">{footer.group(1)}</footer>' if footer else "",
        "</div>",
        f'<script src="/apps/financeiro/static/app.js?v={app_js_version}"></script>',
    ]
    return "\n".join(parts)


@app.route("/apps/financeiro")
@login_required
def financeiro_page():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"erro": "acesso negado"}), 403
    active_view = finance_view_from_request()
    finance_content = (
        "<script>"
        f"window.FINANCEIRO_ALLOWED = {json.dumps(allowed_resources_for_app(usuario, 'financeiro'))};"
        f"window.FINANCEIRO_INITIAL_VIEW = {json.dumps(active_view)};"
        "</script>"
        + extract_finance_content(active_view)
    )
    return render_template(
        "integrated_app.html",
        active_page=FINANCEIRO_ACTIVE_PAGES.get(active_view, "dashboards"),
        app_nome="Financeiro",
        app_style="",
        app_content=finance_content,
        **portal_context(usuario),
    )


@app.route("/apps/financeiro/original")
@login_required
def financeiro_original_page():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"erro": "acesso negado"}), 403
    source = (FINANCEIRO_DIR / "source.html").read_text(encoding="utf-8", errors="replace")
    source = source.replace('href="styles.css"', 'href="/apps/financeiro/static/styles.css"')
    source = source.replace('<script src="../shared/remote-store.js"></script>', "")
    app_js_version = (FINANCEIRO_STATIC_DIR / "app.js").stat().st_mtime_ns
    source = source.replace(
        '<script src="app.js"></script>',
        (
            "<script>"
            f"window.FINANCEIRO_ALLOWED = {json.dumps(allowed_resources_for_app(usuario, 'financeiro'))};"
            "</script>"
            f'<script src="/apps/financeiro/static/app.js?v={app_js_version}"></script>'
        ),
    )
    source = apply_standalone_theme(source)
    return Response(source, content_type="text/html; charset=utf-8")


@app.route("/apps/financeiro/static/<path:filename>")
@login_required
def financeiro_static(filename):
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"erro": "acesso negado"}), 403
    response = send_from_directory(FINANCEIRO_STATIC_DIR, filename)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.route("/apps/financeiro/api/state", methods=["GET", "PUT"])
@login_required
def financeiro_state_api():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"erro": "acesso negado"}), 403
    if request.method == "GET":
        state = get_finance_state()
        revision = finance_state_revision(state)
        if request.args.get("revision") == revision:
            return jsonify({"ok": True, "changed": False, "revision": revision})
        return jsonify({"ok": True, "changed": True, "revision": revision, "state": state})
    data = request.get_json(silent=True) or {}
    expected_revision = str(data.get("revision") or "").strip()
    if not expected_revision:
        return jsonify({
            "error": "Atualize a tela antes de salvar os dados financeiros.",
            "code": "finance_revision_required",
        }), 428
    with _finance_state_lock:
        current_state = get_finance_state()
        current_revision = finance_state_revision(current_state)
        if expected_revision != current_revision:
            return jsonify({
                "error": "Os dados financeiros foram atualizados em outra aba.",
                "code": "finance_revision_conflict",
                "currentRevision": current_revision,
            }), 409
        state = save_finance_state(data.get("state") or {})
    return jsonify({
        "ok": True,
        "changed": True,
        "revision": finance_state_revision(state),
        "state": state,
    })


@app.route("/apps/financeiro/api/titles-report-pdf", methods=["POST"])
@login_required
def financeiro_titles_report_pdf_api():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"error": "Acesso negado."}), 403

    data = request.get_json(silent=True) or {}
    report_type = str(data.get("tipo") or "").upper()
    required_resource = {"AP": "pagar", "AR": "receber"}.get(report_type)
    if not required_resource:
        return jsonify({"error": "Tipo de relatório inválido."}), 400

    allowed = allowed_resources_for_app(usuario, "financeiro")
    if "*" not in allowed and required_resource not in allowed:
        return jsonify({"error": "Acesso negado a este relatório."}), 403

    raw_ids = data.get("tituloIds")
    if not isinstance(raw_ids, list):
        return jsonify({"error": "Informe as contas que devem compor o relatório."}), 400
    title_ids = list(dict.fromkeys(
        str(title_id).strip() for title_id in raw_ids if str(title_id).strip()
    ))
    if len(title_ids) > 2000:
        return jsonify({"error": "O relatório excede o limite de 2000 contas. Reduza o filtro."}), 413

    state = get_finance_state()
    expected_revision = str(data.get("revision") or "").strip()
    if expected_revision != finance_state_revision(state):
        return jsonify({
            "error": "Os dados financeiros foram atualizados. Aguarde a sincronização e gere o relatório novamente."
        }), 409
    title_by_id = {
        str(title.get("id")): title
        for title in state.get("titulos", [])
        if isinstance(title, dict) and title.get("id") and title.get("tipo") == report_type
    }
    if any(title_id not in title_by_id for title_id in title_ids):
        return jsonify({
            "error": "As contas foram atualizadas. Atualize a tela e gere o relatório novamente."
        }), 409
    titles = [title_by_id[title_id] for title_id in title_ids]

    raw_filters = data.get("filtros") if isinstance(data.get("filtros"), list) else []
    filters = []
    for item in raw_filters[:8]:
        if not isinstance(item, dict):
            continue
        filters.append((str(item.get("label") or "")[:60], str(item.get("value") or "")[:180]))

    try:
        output, attachment_count = build_finance_titles_pdf(
            state,
            titles,
            report_type,
            filters,
            FINANCEIRO_ATTACHMENTS_DIR,
        )
    except FinancePdfReportError as exc:
        return jsonify({"error": str(exc)}), 422
    except RuntimeError:
        app.logger.exception("Dependências indisponíveis para gerar o relatório financeiro")
        return jsonify({"error": "O servidor não está preparado para gerar o PDF."}), 503
    except Exception:
        app.logger.exception("Falha ao gerar relatório financeiro em PDF")
        return jsonify({"error": "Não foi possível gerar o relatório em PDF."}), 500

    filename = (
        "contas-a-pagar" if report_type == "AP" else "contas-a-receber"
    ) + f"_{dt.date.today().isoformat()}.pdf"
    response = send_file(
        output,
        mimetype="application/pdf",
        as_attachment=False,
        download_name=filename,
        max_age=0,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Finance-Pdf-Attachments"] = str(attachment_count)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.route("/apps/financeiro/api/import-pdf", methods=["POST"])
@login_required
def financeiro_import_pdf_api():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"erro": "acesso negado"}), 403

    upload = request.files.get("file")
    if not upload or not upload.filename:
        return jsonify({"error": "Selecione um arquivo PDF."}), 400
    if Path(secure_filename(upload.filename)).suffix.lower() != ".pdf":
        return jsonify({"error": "O arquivo deve estar no formato PDF."}), 400

    raw = upload.stream.read(MAX_FINANCE_PDF_BYTES + 1)
    if len(raw) > MAX_FINANCE_PDF_BYTES:
        return jsonify({"error": "O PDF excede o limite de 15 MB."}), 413
    if not raw.startswith(b"%PDF-"):
        return jsonify({"error": "O arquivo enviado não é um PDF válido."}), 400

    try:
        with tempfile.TemporaryDirectory(prefix="financeiro-upload-") as temp_dir:
            pdf_path = Path(temp_dir) / "extrato.pdf"
            pdf_path.write_bytes(raw)
            parsed = extract_bank_statement_pdf(pdf_path)
    except FinancePdfImportError as exc:
        return jsonify({"error": str(exc)}), 422

    return jsonify({"ok": True, **parsed})


@app.route("/apps/financeiro/api/import-installments-pdf", methods=["POST"])
@login_required
def financeiro_import_installments_pdf_api():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"error": "Acesso negado."}), 403

    upload = request.files.get("file")
    if not upload or not upload.filename:
        return jsonify({"error": "Selecione o PDF com as parcelas."}), 400
    if Path(secure_filename(upload.filename)).suffix.lower() != ".pdf":
        return jsonify({"error": "O arquivo deve estar no formato PDF."}), 400

    raw = upload.stream.read(MAX_FINANCE_PDF_BYTES + 1)
    if len(raw) > MAX_FINANCE_PDF_BYTES:
        return jsonify({"error": "O PDF excede o limite de 15 MB."}), 413
    if not raw.startswith(b"%PDF-"):
        return jsonify({"error": "O arquivo enviado não é um PDF válido."}), 400

    try:
        with tempfile.TemporaryDirectory(prefix="financeiro-parcelas-upload-") as temp_dir:
            pdf_path = Path(temp_dir) / "parcelas.pdf"
            pdf_path.write_bytes(raw)
            parsed = extract_installment_pdf(pdf_path)
    except FinancePdfImportError as exc:
        return jsonify({"error": str(exc)}), 422

    return jsonify({"ok": True, **parsed})


@app.route("/api/finance/reminders/run", methods=["POST"])
@login_required
def finance_reminders_run():
    return jsonify({"ok": True, "message": "Avisos financeiros ainda nao configurados neste portal."})


@app.route("/api/finance/ai-status")
@login_required
def finance_ai_status():
    return jsonify({
        "ok": True,
        "status": "disabled",
        "message": "Pesquisa financeira ainda nao configurada neste portal.",
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "details": [],
    })


@app.route("/api/finance/purchase-research", methods=["POST"])
@login_required
def finance_purchase_research():
    return jsonify({"error": "Pesquisa de compras ainda nao configurada neste portal."}), 501


@app.route("/api/finance/attachments", methods=["GET", "POST", "DELETE"])
@login_required
def finance_attachments():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"error": "Acesso negado."}), 403

    def requested_attachment_name():
        value = str(request.args.get("path") or "").strip()
        if not value or Path(value).name != value or secure_filename(value) != value:
            return ""
        return value

    if request.method == "GET":
        filename = requested_attachment_name()
        if not filename:
            return jsonify({"error": "Anexo inválido."}), 400
        response = send_from_directory(FINANCEIRO_ATTACHMENTS_DIR, filename, conditional=True)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    if request.method == "DELETE":
        filename = requested_attachment_name()
        if not filename:
            return jsonify({"error": "Anexo inválido."}), 400
        attachment_path = FINANCEIRO_ATTACHMENTS_DIR / filename
        try:
            attachment_path.unlink(missing_ok=True)
        except OSError:
            return jsonify({"error": "Não foi possível remover o anexo."}), 500
        return ("", 204)

    upload = request.files.get("file")
    if not upload or not upload.filename:
        return jsonify({"error": "Selecione um PDF ou imagem."}), 400
    original_name = secure_filename(upload.filename)
    suffix = Path(original_name).suffix.lower()
    allowed_suffixes = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
    if suffix not in allowed_suffixes:
        return jsonify({"error": "Formato permitido: PDF, PNG, JPG, WEBP ou GIF."}), 400

    raw = upload.stream.read(MAX_FINANCE_ATTACHMENT_BYTES + 1)
    if len(raw) > MAX_FINANCE_ATTACHMENT_BYTES:
        return jsonify({"error": "O anexo excede o limite de 15 MB."}), 413
    valid_magic = (
        (suffix == ".pdf" and raw.startswith(b"%PDF-"))
        or (suffix == ".png" and raw.startswith(b"\x89PNG\r\n\x1a\n"))
        or (suffix in {".jpg", ".jpeg"} and raw.startswith(b"\xff\xd8\xff"))
        or (suffix == ".webp" and raw.startswith(b"RIFF") and raw[8:12] == b"WEBP")
        or (suffix == ".gif" and raw.startswith((b"GIF87a", b"GIF89a")))
    )
    if not valid_magic:
        return jsonify({"error": "O conteúdo do anexo não corresponde ao formato informado."}), 400

    attachment_id = secure_filename(request.form.get("attachmentId") or "")
    if not attachment_id:
        attachment_id = hashlib.sha256(raw).hexdigest()[:24]
    filename = f"{attachment_id}-{hashlib.sha256(raw).hexdigest()[:16]}{suffix}"
    FINANCEIRO_ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)
    (FINANCEIRO_ATTACHMENTS_DIR / filename).write_bytes(raw)
    mime = mimetypes.guess_type(original_name)[0] or "application/octet-stream"
    return jsonify({
        "attachment": {
            "id": attachment_id,
            "name": original_name,
            "mime": mime,
            "size": len(raw),
            "path": filename,
            "url": url_for("finance_attachments", path=filename),
        }
    })


def _finance_attachment_pdf_from_request():
    filename = str(request.args.get("path") or "").strip()
    if not filename or Path(filename).name != filename or secure_filename(filename) != filename:
        return None
    attachment_path = FINANCEIRO_ATTACHMENTS_DIR / filename
    if attachment_path.suffix.lower() != ".pdf" or not attachment_path.is_file():
        return None
    return attachment_path


@app.route("/api/finance/attachments/payment-code-info")
@login_required
def finance_attachment_payment_code_info():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"error": "Acesso negado."}), 403
    attachment_path = _finance_attachment_pdf_from_request()
    if attachment_path is None:
        return jsonify({"error": "PDF não encontrado."}), 404
    try:
        page = max(1, min(60, int(request.args.get("page") or 1)))
        region = max(1, min(10, int(request.args.get("region") or 1)))
        items = extract_installment_pdf_page(attachment_path, page)
        item = items[min(region - 1, len(items) - 1)] if items else None
    except (ValueError, FinancePdfImportError) as exc:
        return jsonify({"error": str(exc)}), 422
    if not item:
        return jsonify({"error": "Código de pagamento não reconhecido nesta página."}), 422
    return jsonify({"ok": True, "payment": item})


@app.route("/api/finance/attachments/payment-code-image")
@login_required
def finance_attachment_payment_code_image():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"error": "Acesso negado."}), 403
    attachment_path = _finance_attachment_pdf_from_request()
    if attachment_path is None:
        return jsonify({"error": "PDF não encontrado."}), 404
    try:
        page = max(1, min(60, int(request.args.get("page") or 1)))
        region = max(1, min(10, int(request.args.get("region") or 1)))
        regions = max(region, min(10, int(request.args.get("regions") or 1)))
    except ValueError:
        return jsonify({"error": "Página ou região inválida."}), 400
    kind = "qr" if request.args.get("kind") == "qr" else "barcode"

    try:
        from PIL import Image, ImageOps
        with tempfile.TemporaryDirectory(prefix="financeiro-codigo-") as temp_dir:
            prefix = Path(temp_dir) / "page"
            subprocess.run(
                [
                    "pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
                    "-r", "240", "-png", str(attachment_path), str(prefix),
                ],
                check=True, capture_output=True, timeout=45,
            )
            with Image.open(str(prefix) + ".png") as source:
                image = source.convert("RGB")
                width, height = image.size
                region_height = height / regions
                top = (region - 1) * region_height
                if kind == "qr":
                    crop_box = (
                        int(width * 0.58), int(top + region_height * 0.36),
                        int(width * 0.77), int(top + region_height * 0.68),
                    )
                else:
                    crop_box = (
                        int(width * 0.19), int(top + region_height * 0.76),
                        int(width * 0.79), int(top + region_height * 0.97),
                    )
                cropped = ImageOps.expand(image.crop(crop_box), border=24, fill="white")
                output = BytesIO()
                cropped.save(output, format="PNG", optimize=True)
                output.seek(0)
    except (OSError, subprocess.SubprocessError):
        return jsonify({"error": "Não foi possível gerar a imagem do código."}), 500
    return send_file(output, mimetype="image/png", max_age=0)


@app.route("/api/finance/pix-code", methods=["POST"])
@login_required
def finance_pix_code():
    usuario = current_user_or_logout()
    if not app_visible_to_user({"app_key": "financeiro"}, usuario):
        return jsonify({"error": "Acesso negado."}), 403
    data = request.get_json(silent=True) or {}
    try:
        pix = build_static_pix_payload(
            key=data.get("key"),
            key_type=data.get("keyType"),
            amount=data.get("amount"),
            merchant_name=data.get("merchantName"),
            merchant_city=data.get("merchantCity"),
        )
        import qrcode

        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=10,
            border=4,
        )
        qr.add_data(pix["payload"])
        qr.make(fit=True)
        image = qr.make_image(fill_color="black", back_color="white")
        output = BytesIO()
        image.save(output, format="PNG")
        image_data = base64.b64encode(output.getvalue()).decode("ascii")
    except PixPayloadError as exc:
        return jsonify({"error": str(exc)}), 422
    except Exception:
        app.logger.exception("Falha ao gerar QR Code Pix")
        return jsonify({"error": "Não foi possível gerar o QR Code Pix."}), 500

    return jsonify({
        "ok": True,
        **pix,
        "image": f"data:image/png;base64,{image_data}",
    })


@app.route("/api/finance/attachments/decode", methods=["POST"])
@login_required
def finance_attachment_decode():
    return jsonify({"ok": False, "message": "Leitura de anexos ainda nao configurada neste portal."})


@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    login = str(data.get("login") or "").strip()
    senha = str(data.get("senha") or "").strip()
    if not login or not senha:
        return jsonify({"erro": "login e senha sao obrigatorios"}), 400

    row = get_user_by_login(login)
    if not row:
        return jsonify({"erro": "credenciais invalidas"}), 401
    if int(row.get("ativo") or 0) != 1:
        return jsonify({"erro": "usuario inativo"}), 403

    senha_db = str(row.get("senha") or "")
    senha_ok = False
    try:
        senha_ok = check_password_hash(senha_db, senha)
    except Exception:
        senha_ok = False

    if not senha_ok and senha_db == senha and not CLOUD_READ_ONLY:
        senha_ok = True
        conn = get_auth_conn()
        cur = conn.cursor()
        cur.execute(
            "UPDATE usuarios SET senha=%s WHERE id=%s",
            (generate_password_hash(senha), row["id"]),
        )
        conn.commit()
        cur.close()
        conn.close()

    if not senha_ok:
        return jsonify({"erro": "credenciais invalidas"}), 401

    session["usuario_id"] = int(row["id"])
    session["usuario_login"] = row["login"]
    return jsonify({"ok": True, "usuario": public_user(row)})


@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/me")
@login_required
def api_me():
    row = get_user_by_id(session["usuario_id"])
    if not row:
        return jsonify({"erro": "usuario nao encontrado"}), 404
    return jsonify({"ok": True, "usuario": public_user(row)})


@app.route("/api/apps")
@login_required
def api_apps():
    usuario = current_user_or_logout()
    if not usuario:
        return jsonify({"erro": "usuario nao encontrado"}), 404
    return jsonify({"ok": True, "apps": visible_apps_for_user(usuario)})


@app.route("/api/clientes-modulos")
@login_required
def api_client_contracts():
    return jsonify({"ok": True, **client_contracts_payload()})


@app.route("/api/clientes-modulos/ativo")
@login_required
def api_active_client_contract():
    payload = client_contracts_payload()
    if payload["configuredClientMissing"]:
        return jsonify({"erro": "CLIENTE_DEPLOY_ID nao corresponde a nenhum cliente cadastrado"}), 404
    if not payload["activeClient"]:
        return jsonify({"erro": "nenhum cliente ativo encontrado"}), 404
    return jsonify(
        {
            "ok": True,
            "client": payload["activeClient"],
            "activeClientId": payload["activeClientId"],
            "configuredClientId": payload["configuredClientId"],
            "selectedByEnv": payload["selectedByEnv"],
            "updatedAt": payload["updatedAt"],
        }
    )


@app.route("/api/clientes-modulos/clientes", methods=["POST"])
@login_required
def api_create_client_contract():
    _, error = current_admin_or_json_error()
    if error:
        return error
    try:
        create_client_contract(request.get_json(silent=True) or {})
        return jsonify({"ok": True, **client_contracts_payload()}), 201
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400


@app.route("/api/clientes-modulos/clientes/<client_id>", methods=["PUT"])
@login_required
def api_update_client_contract(client_id):
    _, error = current_admin_or_json_error()
    if error:
        return error
    try:
        update_client_contract(client_id, request.get_json(silent=True) or {})
        return jsonify({"ok": True, **client_contracts_payload()})
    except LookupError as exc:
        return jsonify({"erro": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"erro": str(exc)}), 400


@app.route("/api/clientes-modulos/clientes/<client_id>", methods=["DELETE"])
@login_required
def api_delete_client_contract(client_id):
    _, error = current_admin_or_json_error()
    if error:
        return error
    try:
        delete_client_contract(client_id)
        return jsonify({"ok": True, **client_contracts_payload()})
    except LookupError as exc:
        return jsonify({"erro": str(exc)}), 404


@app.route("/api/config/theme", methods=["POST"])
@login_required
def api_config_theme():
    data = request.get_json(silent=True) or {}
    tema = set_theme(str(data.get("tema") or "rio_branco").strip())
    return jsonify({"ok": True, "tema": tema})


@app.errorhandler(mysql.connector.Error)
def db_error(exc):
    status = 500
    detail = str(exc)
    if getattr(exc, "errno", None) == errorcode.ER_ACCESS_DENIED_ERROR:
        detail = "Acesso negado ao MySQL. Confira NS_DB_USER e NS_DB_PASSWORD."
    elif render_db_env_missing():
        detail = (
            "O app esta rodando no Render, mas as variaveis NS_DB_HOST/NS_DB_PORT "
            "nao foram aplicadas. Crie ou sincronize o Blueprint render.yaml na "
            "branch main, ou configure manualmente NS_DB_HOST, NS_DB_PORT, "
            "NS_DB_USER, NS_DB_PASSWORD e NS_DB_NAME no web service."
        )
    return render_template("db_error.html", detalhe=detail), status


from apps.impressoras.source.backend import register_printer_module

register_printer_module(
    app,
    get_conn=get_conn,
    current_user=current_user_or_logout,
    can_access=can_access,
    static_response=static_app_response,
    integrated_redirect=integrated_app_redirect,
    cloud_read_only=CLOUD_READ_ONLY,
)


start_chamados_agenda_scheduler()
start_chamados_conky_scheduler()
warmup_render_riob()


if __name__ == "__main__":
    start_chamados_agenda_scheduler(force=True)
    start_chamados_conky_scheduler()
    app.run(
        host=os.environ.get("NS_HOST", "0.0.0.0"),
        port=int(os.environ.get("NS_PORT") or os.environ.get("PORT", "5600")),
        debug=as_bool(os.environ.get("NS_DEBUG"), True),
    )
