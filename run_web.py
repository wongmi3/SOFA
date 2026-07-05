#!/usr/bin/env python3
"""run_web.py — launch the SOFA web app.

Usage:
    python3 run_web.py

Then open http://127.0.0.1:8000
Pages: Dashboard / Journal / Analysis / Playbook / Knowledge.

AI reviews (Knowledge page) need an Anthropic key:
    export ANTHROPIC_API_KEY="sk-ant-..."
"""
import uvicorn

import config

if __name__ == "__main__":
    uvicorn.run("webapp.main:app", host=config.WEB_HOST, port=config.WEB_PORT)
