#!/usr/bin/env bash
# Run only on a fresh Linux GitHub Actions runner. Requires Android SDK cmdline tools,
# Python 3, access to /dev/kvm, and paths to the two already-downloaded signed APKs.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true || { echo "Use a fresh repository CI runner, not a user's device."; exit 2; }
test -f "${1:?0.1.5 APK required}" && test -f "${2:?0.1.6 APK required}"
sdk="${ANDROID_HOME:?ANDROID_HOME is required}"
test -c /dev/kvm || { echo "::error::This runner lacks KVM"; exit 1; }
# Grant access only to the non-root runner's own group for this VM.
sudo chgrp "$(id -gn)" /dev/kvm
sudo chmod g+rw /dev/kvm
test -w /dev/kvm
export PATH="$sdk/cmdline-tools/latest/bin:$sdk/platform-tools:$sdk/emulator:$PATH"
sdkmanager "platform-tools" "emulator" "build-tools;35.0.0" "system-images;android-35;default;x86_64"
export ANDROID_AVD_HOME="$RUNNER_TEMP/qa-vkusolog-avds"
mkdir -p "$ANDROID_AVD_HOME"
printf 'no\n' | avdmanager create avd --name vkusolog016 --package 'system-images;android-35;default;x86_64' --device pixel_5
emulator -accel-check
stage="$(cd "$(dirname "$0")" && pwd)"
export ANDROID_SERIAL=emulator-5554
emulator @vkusolog016 -port 5554 -accel on -memory 4096 -cores 4 -no-window -no-audio -no-snapshot -no-boot-anim -no-metrics -camera-back none -camera-front none -gpu swiftshader_indirect >"$RUNNER_TEMP/vkusolog-emulator.log" 2>&1 &
emupid=$!
teardown() {
  result=$?
  if [ "$result" -ne 0 ]; then
    tail -45 "$RUNNER_TEMP/vkusolog-emulator.log" || true
    adb logcat -b crash -d -t 50 || true
    adb shell dumpsys window windows | grep mCurrentFocus || true
    adb logcat -d -t 500 ActivityManager:I AndroidRuntime:E WindowManager:I '*:S' || true
  fi
  adb emu kill >/dev/null 2>&1 || true
  kill "$emupid" >/dev/null 2>&1 || true
}
trap teardown EXIT
timeout 240 adb wait-for-device
ok=0
for (( i=0; i<150; i++ )); do
    kill -0 "$emupid" || { echo "::error::Android Emulator exited during boot"; exit 1; }
    if [[ "$(adb shell getprop sys.boot_completed | tr -d '\r')" == 1 ]]; then ok=1; break; fi
    sleep 2
done
[[ "$ok" == 1 ]] || { echo "::error::Android Emulator boot timed out"; exit 1; }
ready=0
for (( i=0; i<60; i++ )); do
    if [[ "$(adb shell getprop init.svc.bootanim | tr -d '\r')" == stopped ]] && adb shell pm path android | grep -q '^package:'; then ready=1; break; fi
    sleep 2
done
[[ "$ready" == 1 ]] || { echo "::error::Android framework not ready"; exit 1; }
adb shell settings put global device_provisioned 1
adb shell settings put secure user_setup_complete 1
adb shell settings put global window_animation_scale 0.0
adb shell settings put global transition_animation_scale 0.0
adb shell settings put global animator_duration_scale 0.0
adb shell input keyevent KEYCODE_WAKEUP
adb shell wm dismiss-keyguard
adb shell input keyevent 82
sleep 15
python3 "$stage/upgrade_016_emulator.py" "$1" "$2" --tools "$sdk/build-tools/35.0.0"
