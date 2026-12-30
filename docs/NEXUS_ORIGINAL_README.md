# NEXUS

NEXUS is a personal AI assistant I'm building to run in Termux on Android. It lives in the terminal rather than being an APK, and the idea is to make the phone more useful by giving one assistant access to a set of practical tools.

It's a work in progress. Some parts are more reliable than others, and device-specific features depend on the apps and packages installed on your phone.

## What it can do

- **Chat with an AI model:** currently set up for Groq, with adapters for other compatible providers.
- **Work with files:** search folders, inspect files, read and write text, organise files, and handle archives.
- **PDFs and documents:** find PDFs, extract text, and use OCR for scanned pages when the required packages are installed.
- **Web research:** search for information and read web pages.
- **Photos:** index and search photo descriptions. Photo analysis may require permission and an available provider.
- **Android and Termux tools:** check device information, battery status, clipboard and other features exposed by Termux:API.
- **Terminal and Python:** run commands and small Python tasks from the assistant.
- **Memory and planning:** keep useful notes and work with plans, routines and sessions.

Not every feature works on every Android setup. Optional tools can be unavailable if their system packages or Android permissions are missing.

## Requirements

- Android with **Termux** installed.
- Python 3 and Git.
- An internet connection.
- An API key for a supported AI provider. The default configuration uses Groq.

NEXUS is designed around Termux. It is not a normal Android app and there is currently no APK to install.

## Install

Open Termux and run:

```sh
pkg update && pkg upgrade
pkg install python git
git clone https://github.com/ABHVIKisAFK/nexus.git
cd nexus
python -m pip install requests beautifulsoup4
```

Set up your Groq API key. Create a key in your Groq account, then put it in NEXUS's private config file:

```sh
mkdir -p ~/.nexus
nano ~/.nexus/.env
```

Add this line to the file, replacing the example value with your own key:

```text
GROQ_API_KEY=your_groq_api_key
```

Save the file, then restrict access to it:

```sh
chmod 600 ~/.nexus/.env
```

Start NEXUS from the repository folder:

```sh
python -m nexus
```

Keep your API key private. Don't put it in a source file, commit it to Git, or send it in a screenshot.

## Optional Android and document tools

These packages enable extra features. You don't need all of them just to start NEXUS.

```sh
pkg install poppler tesseract ffmpeg termux-tools termux-api
```

For Android integrations, install the **Termux:API companion app** from the same trusted source as your Termux installation, then install the `termux-api` package above. Android may ask you to grant permissions when a feature is used.

To let NEXUS work with shared phone storage, run:

```sh
termux-setup-storage
```

You can check which optional tools are available from NEXUS's diagnostics.

## Updating

From inside the cloned repository:

```sh
git pull
```

Then start it again:

```sh
python -m nexus
```

## Configuration

The default Groq configuration is in `nexus/config.py`. Provider routing and optional provider settings are handled in `nexus/router.py`. Keep credentials in your local `~/.nexus/.env` file or environment variables, never in the repository.

## Project status

NEXUS is actively being built and tested on a real Android/Termux setup. Expect bugs, incomplete features and changes to commands or configuration. A passing local test suite is useful, but it doesn't mean every provider, Android version or optional integration has been tested.

Before using file-management or shell features, read what the assistant is about to do and check the paths and commands. Back up anything important.

## Contributing

Issues and sensible improvements are welcome. If something fails, include the command you ran, the error message and your Android/Termux setup. Remove API keys, tokens and personal file paths before posting logs.

## License

No licence has been added yet. Until a licence is included, don't assume the code is free to reuse, modify or redistribute.
