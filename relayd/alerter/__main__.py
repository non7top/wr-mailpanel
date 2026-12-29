import logging

from relayd.alerter.push import run
from relayd.common.settings import Settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
run(Settings.load())
