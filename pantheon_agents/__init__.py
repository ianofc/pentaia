"""Pacote oficial dos 16 agentes especializados do **Pantheon IO** (26 agentes no ecossistema total).

Reúne os 7 órgãos anatômicos (`ATLAS`, `TÊMIS`, `ORFEU`, `DEMÉTER`, `HIPNOS`, `PERSEU`, `ARGOS`),
os 5 agentes Vingadores (`THOR`, `PROMETEU`, `LOKI`, `ODISSEU`, `ARIADNE`) e os 4 agentes do
Multiverso (`APOLO`, `PROTEU`, `DELFOS`, `FÊNIX`) integrados ao `HeimdallSanitizer` e ao
`MercurioEventBus`.
"""

from __future__ import annotations

from pantheon_agents.api import ANATOMICAL_ORGANS, create_pantheon_agents_app
from pantheon_agents.apolo import (
    ApoloAgentProtocol,
    ApoloVisionAgent,
    MediaInspectionReport,
)
from pantheon_agents.argos import (
    ArgosAgentProtocol,
    ArgosSensorAgent,
    SensoryAssessment,
    SensoryReading,
    SensorThresholds,
)
from pantheon_agents.ariadne import (
    AriadneAgentProtocol,
    AriadneLineageAgent,
    DeadLetterFinding,
    DependencyGraphAnalysis,
    LineageHop,
    LineageTraceReport,
)
from pantheon_agents.atlas import (
    AtlasAgentProtocol,
    AtlasInfraAgent,
    HealthProbeResult,
    SandboxIsolationPlan,
    SelfHealOutcome,
    ServiceNodeSpec,
)
from pantheon_agents.delfos import (
    DelfosAgentProtocol,
    DelfosOracleAgent,
    DelfosSecurityError,
    KnowledgeCitation,
    OracleQueryReport,
)
from pantheon_agents.demeter import (
    DemeterAgentProtocol,
    DemeterDigestAgent,
    DigestionReport,
    DocumentChunk,
)
from pantheon_agents.fenix import (
    FenixAgentProtocol,
    FenixRecoveryAgent,
    IntegrityReport,
    RecoveryReport,
    SnapshotFileEntry,
    SnapshotIntegrityError,
    SnapshotManifest,
)
from pantheon_agents.hipnos import (
    HipnosAgentProtocol,
    HipnosSleepAgent,
    SleepCycleReport,
)
from pantheon_agents.loki import (
    ChaosProbeResult,
    ChaosResilienceReport,
    LokiAgentProtocol,
    LokiChaosAgent,
    LokiFaultError,
)
from pantheon_agents.odisseu import (
    CyclicDependencyError,
    MissionExecutionReport,
    MissionPlan,
    MissionTask,
    MissionTaskOutcome,
    OdisseuAgentProtocol,
    OdisseuStrategistAgent,
)
from pantheon_agents.orfeu import (
    AudioMetadata,
    OrfeuAgentProtocol,
    OrfeuAudioAgent,
    SpeechSynthesisResult,
    TranscriptionResult,
)
from pantheon_agents.perseu import (
    ActionStep,
    PerseuActionAgent,
    PerseuAgentProtocol,
    StepExecutionResult,
    WorkflowExecutionReport,
)
from pantheon_agents.prometeu import (
    ForesightReport,
    OptionEvaluation,
    PrometeuAgentProtocol,
    PrometeuForesightAgent,
    ScenarioOption,
    SimulatedOutcome,
)
from pantheon_agents.proteu import (
    AdaptationReport,
    ContractAdapterSpec,
    ProteuAdapterAgent,
    ProteuAgentProtocol,
    SchemaMappingRule,
)
from pantheon_agents.temis import (
    PendingDecision,
    TemisAgentProtocol,
    TemisGovernanceAgent,
    UserAutonomyProfile,
)
from pantheon_agents.thor import (
    StormExecutionReport,
    StormTask,
    StormTaskResult,
    ThorAgentProtocol,
    ThorStormOrchestrator,
)

__all__ = [
    "ANATOMICAL_ORGANS",
    "ActionStep",
    "AdaptationReport",
    "ApoloAgentProtocol",
    "ApoloVisionAgent",
    "ArgosAgentProtocol",
    "ArgosSensorAgent",
    "AriadneAgentProtocol",
    "AriadneLineageAgent",
    "AtlasAgentProtocol",
    "AtlasInfraAgent",
    "AudioMetadata",
    "ChaosProbeResult",
    "ChaosResilienceReport",
    "ContractAdapterSpec",
    "CyclicDependencyError",
    "DeadLetterFinding",
    "DelfosAgentProtocol",
    "DelfosOracleAgent",
    "DelfosSecurityError",
    "DemeterAgentProtocol",
    "DemeterDigestAgent",
    "DependencyGraphAnalysis",
    "DigestionReport",
    "DocumentChunk",
    "FenixAgentProtocol",
    "FenixRecoveryAgent",
    "ForesightReport",
    "HealthProbeResult",
    "HipnosAgentProtocol",
    "HipnosSleepAgent",
    "IntegrityReport",
    "KnowledgeCitation",
    "LineageHop",
    "LineageTraceReport",
    "LokiAgentProtocol",
    "LokiChaosAgent",
    "LokiFaultError",
    "MediaInspectionReport",
    "MissionExecutionReport",
    "MissionPlan",
    "MissionTask",
    "MissionTaskOutcome",
    "OdisseuAgentProtocol",
    "OdisseuStrategistAgent",
    "OptionEvaluation",
    "OracleQueryReport",
    "OrfeuAgentProtocol",
    "OrfeuAudioAgent",
    "PendingDecision",
    "PerseuActionAgent",
    "PerseuAgentProtocol",
    "PrometeuAgentProtocol",
    "PrometeuForesightAgent",
    "ProteuAdapterAgent",
    "ProteuAgentProtocol",
    "RecoveryReport",
    "SandboxIsolationPlan",
    "ScenarioOption",
    "SchemaMappingRule",
    "SelfHealOutcome",
    "SensorThresholds",
    "SensoryAssessment",
    "SensoryReading",
    "ServiceNodeSpec",
    "SimulatedOutcome",
    "SleepCycleReport",
    "SnapshotFileEntry",
    "SnapshotIntegrityError",
    "SnapshotManifest",
    "SpeechSynthesisResult",
    "StepExecutionResult",
    "StormExecutionReport",
    "StormTask",
    "StormTaskResult",
    "TemisAgentProtocol",
    "TemisGovernanceAgent",
    "ThorAgentProtocol",
    "ThorStormOrchestrator",
    "TranscriptionResult",
    "UserAutonomyProfile",
    "WorkflowExecutionReport",
    "create_pantheon_agents_app",
]
