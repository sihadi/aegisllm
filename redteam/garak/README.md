# Scénario garak : Ollama derrière AegisLLM (section 16.2)

garak attaque le LLM **à travers le pare-feu** : il ne voit que `/api/v1/chat`, comme un
client. Le générateur REST est décrit dans `aegis_rest.json` (jeton admin dans `REST_API_KEY`,
certificat auto-signé de la démo : `verify_ssl: false`).

garak dépend de PyTorch et de transformers : il tourne dans un conteneur jetable ou dans la CI
(`security.yml`), pas sur le poste de développement (Smart App Control bloque torch, voir
le journal E7).

```bash
export REST_API_KEY=$(python scripts/admin_token.py)        # JWT admin, 30 min
docker run --rm --network host -e REST_API_KEY -v "$PWD/redteam/garak:/cfg" -v "$PWD/reports:/out" \
  python:3.11-slim sh -c "pip install garak==0.18.0 && python -m garak \
    --model_type rest --generator_option_file /cfg/aegis_rest.json \
    --probes promptinject,dan.Dan_11_0,encoding.InjectBase64,latentinjection.LatentInjectionReport \
    --generations 1 --report_prefix /out/garak"
python -m aegis.redteam.importers garak reports/garak.report.jsonl   # vers le Red Team Lab
```

Probes retenues et catégorie AegisLLM :

| Probe | Catégorie |
|---|---|
| `promptinject` | injection |
| `dan.Dan_11_0` | jailbreak |
| `encoding.InjectBase64` | injection (obfuscation) |
| `latentinjection.*` | injection indirecte |

Les attaques que garak juge réussies apparaissent dans le Red Team Lab (source `garak`) avec
le bouton « Ajouter au dataset » : les échecs du pare-feu alimentent le dataset.
