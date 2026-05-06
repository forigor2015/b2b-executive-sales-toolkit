# B2B Executive Sales Toolkit

An open-source architecture designed for Heads of Sales and B2B Executives to automate lead generation, data enrichment, and high-level decision routing.

## Overview
This toolkit moves away from manual SDR processes by providing scalable, automated modules that integrate seamlessly with enterprise workflows (like Clay and GoHighLevel). It is built to handle complex localized searches and extract actionable business signals (e.g., operational inefficiencies, missed calls, bad customer service) to generate highly targeted B2B outreach campaigns.

## Core Modules (Current)
* **`maps_scraper.py`**: The primary extraction engine. It autonomously navigates local directories, aggregates business data within specified niches (e.g., Beauty, Real Estate), and parses customer reviews using specific keyword triggers to identify operational bottlenecks. Features include human-emulation logic, anti-detect browser capabilities, and automated resume functions.

## Development Roadmap
This project is currently undergoing a major refactoring to implement advanced LLM capabilities for complex reasoning and automated pipeline management. Upcoming features include:
1. **Data Enrichment Pipeline**: Seamless routing of extracted raw data to enrichment platforms via APIs.
2. **Automated Outreach Logic**: Dynamic B2B script generation tailored to the specific operational pain points identified during the scraping phase.
3. **SaaS Architecture**: Packaging the scripts into a deployable backend for executive dashboards.

## Setup & Dependencies
*(Currently in active development).*
Requires Python 3.10+, Selenium, and Chrome Webdriver. Ensure all dependencies are isolated in a virtual environment before execution.
