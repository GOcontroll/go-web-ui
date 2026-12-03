import hashlib
import os

# The configuration of the web UI. Since v2.2.3 the package no longer ships this file: postinst
# creates it from /usr/share/go-web-ui/go_webui.conf when it is missing and keeps it across
# upgrades (until v2.2.2 every upgrade overwrote it, so the passkey went back to "Moduline").
# It holds the passkey hash, so it is written with mode 600.
CONF_PATH = "/etc/go_webui.conf"


def get_conf() -> dict:
    conf = {}
    with open(CONF_PATH, "r") as conf_file:
        for line in conf_file.readlines():
            if line.startswith("#"):
                continue
            option = line.split("=", 1)
            if len(option) == 2:
                conf[option[0].strip().lower()] = option[1].strip()
    return conf


def create_default_conf():
    # O_EXCL: never overwrite an existing configuration (same as the old "x" mode).
    fd = os.open(CONF_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as conf_file:
        default_hash = hashlib.sha256("Moduline".encode()).hexdigest()
        conf_file.write(f"""
#the ip the server listens on
ip=127.0.0.1
#the port the server listens on
port=5000
#set pass_hash with a sha256 of your passkey, the default value is the hash of "Moduline"
pass_hash={default_hash}
#blacklist services which are not allowed to be switched with the web UI, comma seperated list
service_blacklist=
#generate a new ssl certificate/key when this program is executed
ssl_gen=false
#set ssl_key with a path to your ssl key, does nothing if ssl_gen is true
ssl_key=
#set ssl_cert with a path to your ssl certificate, does nothing if ssl_gen is true
ssl_cert=
""")


def modify_conf(key: str, val: str):
    try:
        conf = get_conf()
    except FileNotFoundError:
        create_default_conf()
    conf = get_conf()
    conf[key] = val
    write_conf(conf)


def write_conf(conf: dict):
    """Write conf back to CONF_PATH.

    Every line of the existing file stays where it is: comments, the order of the keys and keys this
    function does not know. A key in conf replaces the value on its line; a key that is not in the
    file yet is appended. Until v2.2.3 only six fixed keys were written back, so a passkey change
    through the UI dropped service_blacklist and every comment.

    The file is written next to the original and moved into place (os.replace), with mode 600:
    it holds the passkey hash.
    """
    lines = []
    written = set()
    try:
        with open(CONF_PATH, "r") as conf_file:
            for line in conf_file.read().splitlines():
                key = None
                if not line.startswith("#") and "=" in line:
                    key = line.split("=", 1)[0].strip().lower()
                if key in conf and key not in written:
                    lines.append(f"{key}={conf[key]}")
                    written.add(key)
                else:
                    lines.append(line)
    except FileNotFoundError:
        pass
    for key, value in conf.items():
        if key not in written:
            lines.append(f"{key}={value}")

    tmp_path = CONF_PATH + ".tmp"
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as conf_file:
        conf_file.write("\n".join(lines) + "\n")
    os.chmod(tmp_path, 0o600)  # O_CREAT does not change the mode of a leftover .tmp
    os.replace(tmp_path, CONF_PATH)
