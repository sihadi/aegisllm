#!/bin/sh
# Démarre Ollama puis télécharge le modèle s'il est absent (section 13.2).
set -eu
ollama serve &
PID=$!
until ollama list >/dev/null 2>&1; do sleep 1; done
if ! ollama show "$OLLAMA_MODEL" >/dev/null 2>&1; then
  echo "téléchargement du modèle $OLLAMA_MODEL"
  # Une coupure réseau ne doit pas arrêter le conteneur : Ollama reprend où il s'était arrêté.
  until ollama pull "$OLLAMA_MODEL"; do
    echo "téléchargement interrompu, nouvel essai dans 10 s"
    sleep 10
  done
fi
wait "$PID"
