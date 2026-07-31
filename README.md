# TrueNorth — AI Agency Website

A high-performance, single-page website for **TrueNorth**, an AI Agency specializing in website development, AI workflows, chatbots, voice agents, and virtual assistants. Featuring a pixel-grid design system with interactive generative visuals.

## 🚀 Services Featured

- **Website Development**: High-performance websites and web apps built to convert and scale.
- **AI Workflows**: Automated pipelines for data processing, content generation, and operations.
- **Chatbots & Voice Agents**: 24/7 intelligent customer interaction systems across channels.
- **Virtual Assistants**: Customized AI assistants trained on business operations and admin workflows.

## 🛠️ Technology Stack

- **Core**: Vanilla HTML5, CSS3, JavaScript (ES6+).
- **Graphics & Animation**: Canvas 2D API for real-time generative pixel field and interactive visualizations.
- **Typography**: Custom fonts (`Sneak`).
- **Hosting / Infra**: Optimized for Vercel static hosting.

## 💻 Local Development

Since this is a static site with zero external build dependencies, you can serve it locally using any static file server:

### Option 1: Python (Built-in)
```bash
python -m http.server 8000
```
Then visit `http://localhost:8000` in your browser.

### Option 2: Node.js (`serve`)
```bash
npx serve .
```

## 🌐 Deployment (Vercel)

This codebase includes a pre-configured `vercel.json` with optimized cache controls and security headers.

### Deploying via Vercel CLI
```bash
npx vercel
```

### Deploying via Git
Connect the repository to your Vercel account. Vercel will automatically detect `index.html` and deploy it as a static site without needing any build command.

## 📁 Directory Structure

```text
.
├── index.html       # Main landing page
├── vercel.json      # Vercel deployment configuration
├── assets/          # Media, fonts, scripts, case study assets
└── README.md        # Project documentation
```
