# Network Monitoring and Performance Analysis System

CCS 234 (Networks & Communications) final project

A Python desktop app that discovers devices on a local network, tests connectivity, analyzes performance, gives security recommendations and generates reports.

## Requirements

- Python 3.10 or newer
- Windows 10/11 (primary), Linux or macOS (best effort)
- Windows only: [Npcap](https://npcap.com/) for ARP scanning and packet capture (install with "WinPcap API-compatible mode")
- Administrator rights for ARP scanning, packet capture and the admin device controls; on Windows the app asks for them through a UAC prompt at launch. If you decline, it falls back to a ping sweep and the system ARP table

## Setup

```
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # Linux/macOS
pip install -r requirements.txt
copy .env.example .env          # Windows (use cp on Linux/macOS), then edit values
```

Email settings can also be entered from the **Settings** page in the app, which saves them to `.env`. For Gmail or Outlook, turn on 2-step verification and use an app password, not your normal password.

## Run

```
python src/main.py
```

## Features

Core: network discovery, connectivity testing, network statistics, report generator, security recommendations.

Bonus: GUI, dashboard charts and live latency graph, real-time monitoring, PDF export, email notifications, port scanner, packet capture, scan history, MAC vendor lookup, new-device alerts, network health score, email settings page, choice of where reports are saved.

Admin/user: login with admin and viewer roles, a graphical network map (router in the center with each device around it), device naming, whitelisting, an enforce-whitelist mode, and admin controls to terminate a device's connection or limit its bandwidth.

## Roles and device control

On first launch the app asks you to create an **admin** account. After that, the login screen offers **admin** sign-in or **Continue as viewer**.

- **Viewer** is the full experience: the graphical network map plus every monitoring and analysis page (dashboard, discovery, connectivity, port scan, monitor, capture, security, reports, settings). It has no control actions.
- **Admin** is a lean control console: a single page that scans the network and manages the devices it finds.

The **Admin** page can scan, rename a device, whitelist it, terminate its connection, or limit its bandwidth. Terminate and limit work by ARP spoofing on the local network, so they need **administrator rights and Npcap** (the same as ARP scanning). They only act on devices on your own subnet and refuse the router and this machine; closing the app restores every device.

Turning on **Enforce whitelist** blocks every device that is not whitelisted, including new devices found by later scans. Turning it off, logging out or closing the app releases them.

> Only use the terminate and bandwidth-limit controls on a network you administer and on devices you are authorized to test. On a stock ISP router (no SSH) this is the host-side method; the equivalent on a router you control is its parental-control / QoS settings.

## Project structure

```
src/
  main.py        entry point
  gui/           main window and feature tabs
  core/          discovery, ping, stats, monitoring, port scan, capture, security, enforcement
  reports/       text/CSV reports and PDF export
  services/      database, authentication and email notifications
  utils/         shared helpers and config
```
