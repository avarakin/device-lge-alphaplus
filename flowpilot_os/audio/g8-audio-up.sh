#!/bin/sh
# g8-audio-up.sh — LG G8 speaker bring-up + volume keeper (Ubuntu Touch port).
#
# Speaker path: PCM hw:0,0 (MultiMedia1) -> SEC_MI2S_RX route -> TFA9872
# smart amp -> speaker. Proven audible 2026-12-16 (engage.wav chimes,
# user-confirmed). UT-adapted port of the AGNOS recipe
# (/data/g8-persistent/g8-audio-up.sh) — see COMMA_PORT.md §29.
#
# UT facts this script encodes (all measured on 2026-12-16):
#   - ADSP is ONLINE at boot and the ASoC card (sm8150-tavil-snd-card) +
#     /dev/snd nodes register on their own (udev) — steps 1-3 are no-op
#     safety nets for slow/failed registration (AGNOS needed real work).
#   - Route 'SEC_MI2S_RX Audio Mixer MultiMedia1' (numid 2711) is a
#     2-boolean switch; only the first boolean takes (readback stays
#     on,off) and that is sufficient for audio (verified by ear).
#   - 'TFA9872 Status Control' (numid 3233) must be ON (amp enable); it
#     persists across stream close. AGNOS's recipe lacked this widget.
#   - 'Force AMP Power Down' (numid 3246) must be off (default: off).
#   - 'Playback 0 Volume' (numid 3447, 0..8192 = 0..81.92 dB) is GATED:
#     writes are silently dropped unless the PCM stream is open, and the
#     value resets to 0 when the stream closes. soundd holds one long-lived
#     PortAudio stream, so the keeper loop below sets the volume while a
#     stream is up. Level: G8_AUDIO_VOLUME (0.01 dB steps; 5000 = 50.00 dB).
set -u

ROUTE_NUMID=2711    # SEC_MI2S_RX Audio Mixer MultiMedia1
TFA_NUMID=3233      # TFA9872 Status Control
FORCEPD_NUMID=3246  # Force AMP Power Down
VOL_NUMID=3447      # Playback 0 Volume (device 0 = MultiMedia1 = hw:0,0)
VOL="${G8_AUDIO_VOLUME:-5000}"
CARD=/proc/asound/card0
PCM_STATUS="$CARD/pcm0p/sub0/status"
BOOT_ADSP=/sys/kernel/boot_adsp/boot

log() { echo "[g8-audio-up] $*"; }

adsp_state() {
  for d in /sys/bus/msm_subsys/devices/subsys*; do
    if [ "$(cat "$d/name" 2>/dev/null)" = "adsp" ]; then
      cat "$d/state" 2>/dev/null
      return
    fi
  done
}

# 1. ADSP (no-op safety net: ONLINE at UT boot).
st="$(adsp_state)"
if [ -z "$st" ]; then
  log "no adsp subsys node found; continuing (card may still register)"
elif [ "$st" != "ONLINE" ]; then
  [ -w "$BOOT_ADSP" ] && echo 1 > "$BOOT_ADSP" 2>/dev/null
  i=0
  while [ "$i" -lt 30 ] && [ "$(adsp_state)" != "ONLINE" ]; do
    sleep 1
    i=$((i + 1))
  done
  log "adsp state: $(adsp_state)"
else
  log "adsp already ONLINE"
fi

# 2. Sound card (no-op safety net: registers at UT boot; wait if slow).
i=0
while [ ! -e "$CARD" ] && [ "$i" -lt 60 ]; do
  sleep 2
  i=$((i + 2))
done
if [ ! -e "$CARD" ]; then
  log "sound card never appeared after 60s, giving up"
  exit 1
fi
log "card: $(cat "$CARD/id" 2>/dev/null)"

# 3. /dev/snd nodes (no-op safety net: UT udev creates them).
mkdir -p /dev/snd
for d in /sys/class/sound/*; do
  name="$(basename "$d")"
  case "$name" in
    pcm* | control* | hwC* | compr* | timer)
      mm="$(cat "$d/dev" 2>/dev/null)" || continue
      maj="${mm%:*}"
      min="${mm#*:}"
      node="/dev/snd/$name"
      [ -e "$node" ] || mknod "$node" c "$maj" "$min" 2>/dev/null
      chmod 0666 "$node" 2>/dev/null
      ;;
  esac
done

# 4. Route + amp enable (idempotent, retried until the amp widget reads on).
i=0
while [ "$i" -lt 10 ]; do
  amixer cset numid="$ROUTE_NUMID" on,on >/dev/null 2>&1
  amixer cset numid="$TFA_NUMID" on >/dev/null 2>&1
  amixer cset numid="$FORCEPD_NUMID" off >/dev/null 2>&1
  if amixer cget numid="$TFA_NUMID" 2>/dev/null | grep -q "values=on"; then
    break
  fi
  sleep 1
  i=$((i + 1))
done
log "route: $(amixer cget numid="$ROUTE_NUMID" 2>/dev/null | grep '^  : values')"
log "tfa:   $(amixer cget numid="$TFA_NUMID" 2>/dev/null | grep '^  : values')"

# 5. Volume keeper. 'Playback 0 Volume' only accepts writes while a PCM
#    stream is open and resets to 0 on close — so poll for soundd's stream
#    and set the level whenever it is up and the control reads 0.
while :; do
  st="$(head -1 "$PCM_STATUS" 2>/dev/null)"
  case "$st" in
    *RUNNING* | *PREPARED*)
      cur="$(amixer cget numid="$VOL_NUMID" 2>/dev/null | grep '^  : values' | tr -dc '0-9')"
      if [ "${cur:-0}" = "0" ]; then
        amixer cset numid="$VOL_NUMID" "$VOL" >/dev/null 2>&1
      fi
      ;;
  esac
  sleep 0.5
done