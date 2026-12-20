-- Base séparée pour les métadonnées MLflow (la base métier est POSTGRES_DB).
CREATE DATABASE mlflow;
-- Base séparée pour Langfuse (traces du LLM, E5).
CREATE DATABASE langfuse;
