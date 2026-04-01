import sys
import os

# 禁用代理，防止通过本地代理连接
os.environ.pop('HTTP_PROXY', '')
os.environ.pop('HTTPS_PROXY', '')
os.environ.pop('http_proxy', '')
os.environ.pop('https_proxy', '')

# 为Python 3.8添加Annotated支持
from typing_extensions import Annotated
import typing
if not hasattr(typing, 'Annotated'):
    typing.Annotated = Annotated

import logging

# Set up logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

try:
    logger.info("Starting to import app module...")
    from app.api.api import app
    logger.info("App module imported successfully.")
except Exception as e:
    logger.error(f"Error importing app module: {e}")
    import traceback
    traceback.print_exc()
    exit(1)

if __name__ == "__main__":
    try:
        import uvicorn
        logger.info("Starting uvicorn server...")
        uvicorn.run(app, host="0.0.0.0", port=8000, log_level="debug")
    except Exception as e:
        logger.error(f"Error running uvicorn server: {e}")
        import traceback
        traceback.print_exc()
        exit(1)