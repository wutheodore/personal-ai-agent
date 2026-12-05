# Briseis web chat

This directory is a separate, chat-only web entry point. It does not expose the desktop app's local workspace, file tools, memory, or project data.

## Vercel project

- Import the public repository wutheodore/personal-ai-agent.
- Set the project root directory to frontend/web.
- Use the Singapore function region (sin1) to keep the chat function close to Alibaba Cloud Model Studio's Singapore endpoint.
- The website is static HTML with server functions for chat, knowledge extraction, Voice Detector, and Image Generator.

## Required Vercel environment variables

Set these in the Vercel project settings, not in source control:

- DASHSCOPE_API_KEY — a Singapore-region Model Studio API key.
- DASHSCOPE_BASE_URL — the Singapore workspace-compatible base URL, ending in /compatible-mode/v1.
- BRISEIS_ALLOWED_ORIGINS — comma-separated exact origins, for example https://briseis.lol,https://www.briseis.lol. Add the final Vercel project alias only if needed for a preview.

The function accepts only Singapore Model Studio hosts and sends at most ten recent chat messages with a 400-token output cap. Thinking is disabled to reduce token use. Do not put an API key in browser code, GitHub, or the public website.

## Before making the site public

Configure a Vercel Firewall rate-limit rule for POST /api/chat (start with 5 requests per IP per minute). Review the current Vercel plan and Model Studio usage controls before adding a paid balance. The chat notice tells visitors that prompts are sent to Alibaba Cloud Model Studio in Singapore.