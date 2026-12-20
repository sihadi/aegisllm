#!/bin/sh
# Démarre Ollama puis télécharge le modèle s'il est absent (section 13.2).
set -eu
ollama serve &
PID=$!
until ollama list >/dev/null 2>&1; do sleep 1; done
if ! ollama show "$OLLAMA_MODEL" >/dev/null 2>&1; then
  echo "téléchargement du modèle $OLLAMA_MODEL"
  ollama pull "$OLLAMA_MODEL"
fi
wait "$PID"
