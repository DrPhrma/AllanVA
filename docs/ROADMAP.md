# AllanVA implementation roadmap

This roadmap is a target, not a claim that the listed features already exist.

## Foundation
- [x] Native Android project scaffold
- [x] Initial Compose interface
- [x] CI workflow for debug APK
- [ ] Verify first CI build and resolve build errors
- [ ] Add unit and UI test coverage

## Agent core
- [ ] Provider abstraction and BYOK onboarding
- [ ] Encrypted local credential storage using Android Keystore
- [ ] Agent orchestration, tool registry and permission gates
- [ ] Conversation persistence and user-controlled memory
- [ ] Planning, task tracking and safe execution loop
- [ ] Cancellation, timeouts, retries and structured errors

## Android integration
- [ ] Voice input and speech output
- [ ] Default-assistant eligibility and invocation UX
- [ ] Foreground execution with visible notification where required
- [ ] Explicit permission-based app and device actions
- [ ] Termux bridge as an optional advanced runtime, not a hidden dependency

## Capabilities
- [ ] Web research with source attribution
- [ ] File and document workflows
- [ ] Coding workspace and repository operations
- [ ] User-approved automation and scheduling
- [ ] Diagnostics, audit history and security monitoring

## Release quality
- [ ] Privacy and threat-model review
- [ ] Offline and failure-state handling
- [ ] Accessibility and responsive layouts
- [ ] Release signing and reproducible build checks
- [ ] Install and upgrade testing on physical Android devices
