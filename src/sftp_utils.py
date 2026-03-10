import os
import time
import socket
import logging
import traceback
import paramiko


# -------------------------------------------------
# CONFIGURACIÓN DE LOGS
# -------------------------------------------------
LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"

logging.basicConfig(
    level=logging.INFO,
    format=LOG_FORMAT,
)

logger = logging.getLogger("sftp")

# Log detallado de paramiko a archivo
paramiko.util.log_to_file("paramiko_debug.log", level="DEBUG")


# -------------------------------------------------
# FUNCIÓN PRINCIPAL DE SUBIDA SFTP
# -------------------------------------------------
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
        FTP_PORT (optional, default 22)

    atomic=True -> sube primero .tmp y luego renombra
    """

    host = os.environ.get("FTP_HOST")
    user = os.environ.get("FTP_USER")
    password = os.environ.get("FTP_PASS")
    port = int(os.environ.get("FTP_PORT", "22"))

    if not host or not user or not password:
        raise RuntimeError("Missing SFTP credentials in environment variables")

    if not os.path.isfile(local_path):
        raise FileNotFoundError(f"Local file not found: {local_path}")

    filename = os.path.basename(local_path)
    remote_path = f"{remote_dir.rstrip('/')}/{filename}"
    temp_path = f"{remote_path}.tmp"

    last_error = None

    logger.info("========== SFTP UPLOAD START ==========")
    logger.info("Host: %s", host)
    logger.info("Port: %s", port)
    logger.info("User: %s", user)
    logger.info("Local path: %s", local_path)
    logger.info("Remote dir: %s", remote_dir)
    logger.info("Remote path: %s", remote_path)
    logger.info("Retries: %s", retries)
    logger.info("Timeout: %s sec", timeout_sec)
    logger.info("Ensure dir: %s", ensure_dir)
    logger.info("Atomic upload: %s", atomic)

    for attempt in range(1, retries + 1):
        transport = None
        sftp = None
        sock = None

        try:
            logger.info(
                "Attempt %s/%s: opening socket connection...", attempt, retries)

            sock = socket.create_connection((host, port), timeout=timeout_sec)

            logger.info("Socket connection established")

            transport = paramiko.Transport(sock)
            transport.banner_timeout = timeout_sec
            transport.auth_timeout = timeout_sec
            transport.set_keepalive(30)

            logger.info("Starting SSH transport...")
            transport.connect(username=user, password=password)

            logger.info("SSH authentication successful")

            sftp = paramiko.SFTPClient.from_transport(transport)
            logger.info("SFTP session opened successfully")

            if ensure_dir:
                logger.info("Ensuring remote directory exists: %s", remote_dir)
                _ensure_remote_dir(sftp, remote_dir)

            upload_target = temp_path if atomic else remote_path

            logger.info("Uploading file to: %s", upload_target)
            sftp.put(local_path, upload_target)
            logger.info("Upload finished")

            if atomic:
                logger.info("Atomic mode enabled, renaming %s -> %s",
                            temp_path, remote_path)
                try:
                    sftp.remove(remote_path)
                    logger.info("Existing remote file deleted before rename")
                except IOError:
                    logger.info(
                        "Remote file did not exist before rename, continuing")

                sftp.rename(temp_path, remote_path)
                logger.info("Atomic rename completed")

            logger.info("SFTP upload complete")
            logger.info("========== SFTP UPLOAD OK ==========")
            return True

        except paramiko.AuthenticationException as e:
            last_error = e
            logger.error("Authentication failed on attempt %s/%s",
                         attempt, retries)
            logger.error("Error detail: %s", repr(e))
            traceback.print_exc()
            break

        except paramiko.SSHException as e:
            last_error = e
            logger.error("SSH/SFTP error on attempt %s/%s", attempt, retries)
            logger.error("Error detail: %s", repr(e))
            traceback.print_exc()

        except socket.timeout as e:
            last_error = e
            logger.error("Connection timeout on attempt %s/%s",
                         attempt, retries)
            logger.error("Error detail: %s", repr(e))
            traceback.print_exc()

        except OSError as e:
            last_error = e
            logger.error("Network/OS error on attempt %s/%s", attempt, retries)
            logger.error("Error detail: %s", repr(e))
            traceback.print_exc()

        except Exception as e:
            last_error = e
            logger.error("Unexpected error on attempt %s/%s", attempt, retries)
            logger.error("Error type: %s", type(e).__name__)
            logger.error("Error detail: %s", repr(e))
            traceback.print_exc()

        finally:
            if sftp is not None:
                try:
                    sftp.close()
                    logger.info("SFTP session closed")
                except Exception as close_error:
                    logger.warning(
                        "Failed to close SFTP session: %s", close_error)

            if transport is not None:
                try:
                    transport.close()
                    logger.info("Transport closed")
                except Exception as close_error:
                    logger.warning(
                        "Failed to close transport: %s", close_error)

            if sock is not None:
                try:
                    sock.close()
                    logger.info("Socket closed")
                except Exception as close_error:
                    logger.warning("Failed to close socket: %s", close_error)

        if attempt < retries:
            logger.info("Waiting %s seconds before retry...", delay_sec)
            time.sleep(delay_sec)

    logger.error("========== SFTP UPLOAD FAILED ==========")
    raise RuntimeError(
        f"SFTP upload failed after {retries} retries. Last error: {repr(last_error)}")


# -------------------------------------------------
# CREAR DIRECTORIOS REMOTOS SI NO EXISTEN
# -------------------------------------------------
def _ensure_remote_dir(sftp: paramiko.SFTPClient, remote_dir: str):
    dirs = remote_dir.strip("/").split("/")
    current = ""

    for d in dirs:
        current += f"/{d}"
        try:
            sftp.chdir(current)
            logger.info("Remote directory exists: %s", current)
        except IOError:
            logger.info("Creating remote directory: %s", current)
            sftp.mkdir(current)
            sftp.chdir(current)


# -------------------------------------------------
# EJEMPLO DE USO
# -------------------------------------------------
if __name__ == "__main__":
    try:
        sftp_upload(
            local_path=r"C:\ruta\de\tu\archivo.pdf",
            remote_dir="/upload/test",
            retries=4,
            delay_sec=5,
            timeout_sec=15,
            ensure_dir=False,
            atomic=True,
        )
    except Exception as e:
        logger.exception("Final error running sftp_upload: %s", e)
        print("\nRevisa también el archivo: paramiko_debug.log\n")
