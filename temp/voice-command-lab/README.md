# Argos Voice Lab (experiment)

Separate test app `com.argos.voicelab`: speak or type a ride command and see which of
`start`, `pause`, `finish`, `no_action` EmbeddingGemma 2 picks. It only displays the
result; it does not control a ride and does not touch the main Argos app.

- Listening: **항상 듣기** keeps Apple `SFSpeechRecognizer` (`ko-KR` / `en-US`) running in
  the foreground. Speech without the wake word "아르고스" (also 알고스, 아르고, Argos) is
  ignored; the words after it are the command. The screen shows whether recognition
  ran on the device or on Apple's servers.
- Classification: every phrase in `app/commands.json` is embedded at launch; a label's
  score is the cosine similarity to its closest phrase. A non-`no_action` choice is
  accepted only when the top-two margin is at least 0.05 (**from a small typed set, not
  calibrated on ride recordings**) and the command has no negation such as "~지 마" or "don't" (plain rule).
- Every result is appended to the app's `Documents/voice-lab.jsonl`.

The model (`embeddinggemma-2-UD-Q4_K_XL.gguf`), llama.cpp headers and device-only
static libraries are referenced from `Argos-Archived/` (`experiments/iphone-stream-ai`,
`nano-eg2-check/llama.cpp`). Physical iPhone only; there is no simulator build.

```sh
xcodegen generate
xcodebuild -project ArgosVoiceLab.xcodeproj -scheme ArgosVoiceLab -configuration Release \
  -destination 'platform=iOS,name=kafka-iphone' -derivedDataPath /tmp/voicelab-dd \
  -allowProvisioningUpdates build
xcrun devicectl device install app --device 00008130-000934D10260001C \
  /tmp/voicelab-dd/Build/Products/Release-iphoneos/ArgosVoiceLab.app
```

Copy the log off the phone:

```sh
xcrun devicectl device copy from --device 00008130-000934D10260001C \
  --domain-type appDataContainer --domain-identifier com.argos.voicelab \
  --source Documents/voice-lab.jsonl --destination /tmp/voice-lab.jsonl
```
