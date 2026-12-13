# ⚡ `pantheon_agents` — Os 16 Agentes Especializados do Pantheon IO

Pacote modular em Python 3.11+ que reúne os **7 Órgãos Anatômicos**, os **5 Vingadores** e os **4 Agentes do Multiverso** do **Pantheon IO**, todos:

- **100% tipados e contratualizados:** `@runtime_checkable Protocol` + Pydantic v2 (`ConfigDict(extra="forbid")`);
- **Zero-Trust por padrão:** integrados ao `HeimdallSanitizer` (PII/LGPD + bloqueio SQLi/NoSQLi/XSS/SSRF/traversal) e ao `MercurioEventBus` (com `0` dead letters inesperadas);
- **100% testáveis offline:** sem depender de chaves externas ou serviços remotos para operar e validar.

---

## 📦 Agentes Exportados na Raiz (`from pantheon_agents import ...`)

| Grupo | Módulo | Classe Principal | Protocolo | Especialidade |
| :--- | :--- | :--- | :--- | :--- |
| **Órgãos (7)** | `atlas.py` | `AtlasInfraAgent` | `AtlasAgentProtocol` | Health-probes, circuit breaker, self-healing e sandbox isolation |
| **Órgãos (7)** | `temis.py` | `TemisGovernanceAgent` | `TemisAgentProtocol` | Autonomia progressiva SQLite, LGPD e explicabilidade |
| **Órgãos (7)** | `orfeu.py` | `OrfeuAudioAgent` | `OrfeuAgentProtocol` | Parser WAV PCM offline, STT/TTS plugáveis e intenção vocal |
| **Órgãos (7)** | `demeter.py` | `DemeterDigestAgent` | `DemeterAgentProtocol` | ETL multi-formato (`txt/md/csv/json/jsonl`), chunking e MNEMOS |
| **Órgãos (7)** | `hipnos.py` | `HipnosSleepAgent` | `HipnosAgentProtocol` | Poda de memória, consolidação vetorial multi-tenant e FinOps |
| **Órgãos (7)** | `perseu.py` | `PerseuActionAgent` | `PerseuAgentProtocol` | Workflows externos Zero-Trust, anti-SSRF, `dry_run` e idempotência |
| **Órgãos (7)** | `argos.py` | `ArgosSensorAgent` | `ArgosAgentProtocol` | Telemetria local offline (CPU/RAM/disco/latência) e reflexos |
| **Vingadores (5)** | `thor.py` | `ThorStormOrchestrator` | `ThorAgentProtocol` | Fan-out/fan-in paralelo, semáforo, retry/backoff e `fail_fast` |
| **Vingadores (5)** | `prometeu.py` | `PrometeuForesightAgent` | `PrometeuAgentProtocol` | Simulação *What-If* (4 futuros), FinOps e aversão a risco |
| **Vingadores (5)** | `loki.py` | `LokiChaosAgent` | `LokiAgentProtocol` | Red-Team em sombra (`safe_mode=True`) e `inject_fault` |
| **Vingadores (5)** | `odisseu.py` | `OdisseuStrategistAgent` | `OdisseuAgentProtocol` | Seleção de esquadrão, DAG topológico (Kahn) e missões |
| **Vingadores (5)** | `ariadne.py` | `AriadneLineageAgent` | `AriadneAgentProtocol` | Linhagem `correlation_id`, causa-raiz, ciclos (Tarjan+BFS) e Mermaid |
| **Multiverso (4)** | `apolo.py` | `ApoloVisionAgent` | `ApoloAgentProtocol` | Inspeção binária (PNG/JPEG/GIF/BMP/WebP/SVG), anti-XSS/XXE/polyglot e OCR/VLM |
| **Multiverso (4)** | `proteu.py` | `ProteuAdapterAgent` | `ProteuAgentProtocol` | Adaptador polimórfico bidirecional (10 contratos nativos) com duplo gate Heimdall |
| **Multiverso (4)** | `delfos.py` | `DelfosOracleAgent` | `DelfosAgentProtocol` | Oráculo federado PT-BR (Markdown/ADR + MNEMOS + custom) com tenant isolation |
| **Multiverso (4)** | `fenix.py` | `FenixRecoveryAgent` | `FenixAgentProtocol` | Snapshots `sqlite3.backup()` + SHA-256, `PRAGMA` read-only e restore atômico |

---

## 🌐 API HTTP Protegida pelo Heimdall (`pantheon_agents/api.py`)

```python
from pantheon_agents import ANATOMICAL_ORGANS, create_pantheon_agents_app

app = create_pantheon_agents_app()  # GET /health e GET /organs com HeimdallMiddleware
assert len(ANATOMICAL_ORGANS) == 16
```

---

## 🧪 Executar Testes do Pacote

```powershell
# Todos os testes unitários + suítes de regressão das 3 ondas
python -m pytest pantheon_agents/tests -v
```

Para referência completa de todos os 26 agentes e rotas da plataforma, consulte [`docs/INDEX.md`](../docs/INDEX.md) e [`docs/AGENTS_CATALOG.md`](../docs/AGENTS_CATALOG.md).
