import os
import time
import logging
import paramiko


logger = logging.getLogger("sftp")


def sftp_upload(
    local_path: str,
    remote_dir: str,
    retries: int = 4,
    delay_sec: int = 5,
    timeout_sec: int = 15,
    ensure_dir: bool = False,
    atomic: bool = True,
):
    """
    Upload file via SFTP using env credentials:
        FTP_HOST
        FTP_USER
        FTP_PASS

    atomic=True → sube primero .tmp y luego renombra
    """

    host = os.environ.get("FTP_HOST")
    user = os.environ.get("FTP_USER")
    password = os.environ.get("FTP_PASS")

    if not host or not user or not password:
        raise RuntimeError("Missing FTP credentials in .env")

    filename = os.path.basename(local_path)
    remote_path = f"{remote_dir}/{filename}"
    temp_path = remote_path + ".tmp"

    for attempt in range(1, retries + 1):
        try:
            transport = paramiko.Transport((host, 22))
            transport.connect(username=user, password=password)

            sftp = paramiko.SFTPClient.from_transport(transport)

            if ensure_dir:
                _ensure_remote_dir(sftp, remote_dir)

            upload_target = temp_path if atomic else remote_path

            logger.info(f"SFTP upload start → {remote_path}")
            sftp.put(local_path, upload_target)

            if atomic:
                sftp.rename(temp_path, remote_path)

            sftp.close()
            transport.close()

            logger.info("SFTP upload complete")
            return

        except Exception as e:
            logger.warning(f"SFTP upload failed attempt {attempt}: {e}")
            time.sleep(delay_sec)

    raise RuntimeError("SFTP upload failed after retries")


def _ensure_remote_dir(sftp, remote_dir):
    dirs = remote_dir.strip("/").split("/")
    current = ""
    for d in dirs:
        current += f"/{d}"
        try:
            sftp.chdir(current)
        except IOError:
            sftp.mkdir(current)
