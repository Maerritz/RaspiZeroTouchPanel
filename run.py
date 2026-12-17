# -*- coding: utf-8 -*-
import argparse

from bootlogo import show_bootlogo
from dashboard import main as dashboard_main


def run(preview=False):
    if preview:
        dashboard_main(preview=True)
        return
    show_bootlogo()
    dashboard_main()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Home Assistant Panel")
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Desktop-Vorschau mit Demo-Werten statt Raspberry Pi und HA",
    )
    run(preview=parser.parse_args().preview)
