# AllanVA

AllanVA is an Android-first personal AI assistant project inspired by PepperVA.

The goal is a capable, modular assistant with a native Android interface and a secure agent engine. The capability target includes voice interaction, multi-provider BYOK, planning, memory, tool use, file operations, web research, coding assistance, automation, diagnostics and security controls.

## Current status

The repository is being bootstrapped from an empty Android application project.

- Native Android application module: initial scaffold
- Compose-based assistant interface: initial scaffold
- Android CI debug build workflow: added, awaiting first verified run
- AI provider connection: not implemented yet
- Secure BYOK credential storage: not implemented yet
- Agent runtime and tools: not implemented yet
- Voice interaction and Android assistant integration: not implemented yet

Placeholder UI is not a functioning AI assistant. Features will be marked complete only after implementation and verification.

## Build

The project uses Gradle, Android Gradle Plugin, Kotlin and Jetpack Compose. CI builds a debug APK using JDK 17 and Gradle 8.9.

## Security principles

- Never commit API keys, tokens, signing credentials or private user data.
- Use explicit permission prompts for sensitive Android capabilities.
- Keep provider credentials local and protect them with Android Keystore-backed encryption.
- Make automation and device actions visible and user-controlled.
- Do not claim an action succeeded until its result is verified.
