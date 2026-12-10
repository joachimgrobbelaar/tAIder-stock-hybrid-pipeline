# trAIda.io — Hybrid Stock Intelligence & MCP Trading Pipeline

Live Testing Preview (Open Access, No Login Required): **http://16.28.75.150/**

> **Testing Disclaimer:** Hosted on a temporary AWS EC2 preview IP while `trAIda.io` domain registration is finalized. `STRICT DEMO MODE ENFORCED` — outputs are experimental and do **not** constitute financial advice.

## Quick Setup via Git CLI

```bash
# 1. Clone the repository
git clone https://github.com/joachimgrobbelaar/tAIder-stock-hybrid-pipeline.git
cd tAIder-stock-hybrid-pipeline

# 2. Install the universal trAIda MCP server
uv tool install ./mcp_server
# (or: pip install ./mcp_server)

# 3. Optional: Run the dashboard locally
python3 -m venv venv && source venv/bin/activate
pip install flask boto3 feedparser requests yfinance
python app.py
```

## Connect `traida-mcp` to Any AI Agent
Add this block to your MCP config (`mcp_config.json`, `claude_desktop_config.json`, or `.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "traida": {
      "command": "traida-mcp",
      "args": [],
      "env": {
        "TRAIDA_BASE_URL": "http://16.28.75.150"
      }
    }
  }
}
```

See [DOCS.md](./DOCS.md) and [trAIda_Quickstart_Setup_Guide.pdf](./trAIda_Quickstart_Setup_Guide.pdf) for the full 6-step tutorial and terminal walkthrough.
