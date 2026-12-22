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
# Chargement en mémoire dès le démarrage, sans délai côté client. Sinon la première question
# déclenche le chargement (plus de 30 s sur ce disque), l'API coupe l'appel à 30 s, Ollama
# abandonne le chargement quand le client se déconnecte, et le modèle ne se charge jamais.
until ollama run "$OLLAMA_MODEL" "OK" >/dev/null 2>&1; do
  echo "préchargement du modèle échoué, nouvel essai dans 10 s"
  sleep 10
done
echo "modèle $OLLAMA_MODEL chargé en mémoire"
wait "$PID"
