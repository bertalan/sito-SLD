"""
Gli script per il server, senza server: si caricano le loro funzioni e si finge il resto.
La prova completa si fa installando il sito su una macchina vuota.
"""
import subprocess
from pathlib import Path

import dj_database_url
import pytest
from dotenv import dotenv_values

SCRIPTS = Path(__file__).parents[3] / 'scripts'


def bash(code, *args, **options):
    return subprocess.run(['bash', '-c', code, 'prova', *map(str, args)],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, **options)


@pytest.mark.parametrize('script', sorted(SCRIPTS.glob('*.sh')), ids=lambda path: path.name)
def test_syntax(script):
    assert bash('bash -n "$1"', script).stderr == ''


# ── 1_install.sh ──

def install(code, *args):
    return bash(f'source "$1"; {code}', SCRIPTS / '1_install.sh', *args)


def test_install_refuses_the_example_values():
    result = install('main')
    assert result.returncode == 1
    for name in ('DOMAIN', 'REPO_URL', 'DB_PASS'):
        assert f'{name} è ancora' in result.stdout


def test_install_writes_the_env_file_and_waits_for_the_mail(tmp_path):
    password = "p@s'/#%:w $ord"
    (tmp_path / '.env.example').write_text((SCRIPTS.parent / '.env.example').read_text())

    result = install('chown() { :; }; DOMAIN=bianchi.example.org; APP_DIR=$2; DB_PASS=$3; install_env_file',
                     tmp_path, password)

    assert result.returncode == 1, result.stderr
    assert 'INSTALLAZIONE IN PAUSA' in result.stdout
    assert (tmp_path / '.env').stat().st_mode & 0o777 == 0o640
    values = dotenv_values(tmp_path / '.env')
    assert values['ALLOWED_HOSTS'] == 'bianchi.example.org,www.bianchi.example.org'
    assert values['WAGTAILADMIN_BASE_URL'] == 'https://bianchi.example.org'
    assert values['PAYPAL_MODE'] == 'off'
    assert len(values['SECRET_KEY']) > 50
    database = dj_database_url.parse(values['DATABASE_URL'])
    assert (database['NAME'], database['USER'], database['PASSWORD']) == ('studio_db', 'studio_user', password)


def test_install_keeps_a_complete_env_file(tmp_path):
    (tmp_path / '.env').write_text('EMAIL_HOST=smtp.bianchi.example.org\nDEFAULT_FROM_EMAIL=Studio <info@bianchi.example.org>\n')

    result = install('chown() { :; }; APP_DIR=$2; install_env_file', tmp_path)

    assert result.returncode == 0, result.stdout
    assert 'smtp.bianchi.example.org' in (tmp_path / '.env').read_text()


@pytest.mark.parametrize('service, accepted', [
    (None, True),
    ('Environment="DJANGO_SETTINGS_MODULE=sld_project.settings.production"\n'
     'ExecStart=gunicorn --bind unix:/run/gunicorn_studio/sld.sock', True),
    # Come lo creava lo script fino alla versione 2.0.0
    ('User=www\nExecStart=gunicorn --bind unix:/www/wwwroot/bianchi.example.org/gunicorn.sock', False),
])
def test_install_stops_before_changing_a_site_installed_differently(tmp_path, service, accepted):
    path = tmp_path / 'gunicorn_studio.service'
    if service:
        path.write_text(service)

    result = install('SERVICE_FILE=$2; check_service; echo prosegue', path)

    assert ('prosegue' in result.stdout) == accepted
    assert result.returncode == (0 if accepted else 1)


def test_nginx_example_is_ready_to_paste():
    text = install('DOMAIN=bianchi.example.org; APP_DIR=/srv/bianchi; show_nginx_http; show_nginx_https').stdout
    assert 'PLACEHOLDER' not in text
    assert 'alias /srv/bianchi/static/;' in text
    assert 'server_name bianchi.example.org;' in text
    assert 'client_max_body_size 25M;' in text


# ── 2_verifiche.sh ──

def check(code):
    return bash(f'source "$1" bianchi.example.org; {code}', SCRIPTS / '2_verifiche.sh').stdout


def test_check_needs_a_domain():
    result = bash('bash "$1"', SCRIPTS / '2_verifiche.sh')
    assert result.returncode == 2
    assert 'Indica il dominio' in result.stdout


@pytest.mark.parametrize('html, expected', [
    ('<title>\n  Studio D&#x27;Onofrio\n</title>', "Studio D'Onofrio"),
    ("<title>Rossi &amp; Figli</title>", 'Rossi & Figli'),
    ('<title> </title>', 'Tag <title> mancante'),
])
def test_page_title(html, expected):
    code = 'fetch() { CODE=200; }; HOME_BODY=$(echo "$2" | tr "\\n" " "); check_seo'
    output = bash(f'source "$1" bianchi.example.org; {code}', SCRIPTS / '2_verifiche.sh', html).stdout
    assert expected in output


@pytest.mark.parametrize('answer, accepted', [
    # LibreSSL, sul Mac: esce con errore anche se il collegamento riesce
    ('echo "New, TLSv1/SSLv3, Cipher is AEAD-AES256-GCM-SHA384"; return 1', True),
    # Rifiutato, ma il nome della versione c'è lo stesso
    ('echo "New, (NONE), Cipher is (NONE)"; echo "    Protocol  : TLSv1.2"; return 1', False),
    ('return 1', False),
])
def test_tls_version(answer, accepted):
    output = check(f'openssl() {{ {answer}; }}; tls -tls1_2 && echo accettata || echo rifiutata')
    assert output.strip() == ('accettata' if accepted else 'rifiutata')
