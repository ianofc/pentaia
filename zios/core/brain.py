import logging
import os
from typing import Any, Dict, Optional

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*args, **kwargs):
        return False

try:
    from zios.identity.priors import get_liquid_prompt
except ImportError:
    from identity.priors import get_liquid_prompt

try:
    from zios.core.config import settings
except Exception:
    try:
        from core.config import settings
    except Exception:
        settings = None

try:
    from google import genai
    from google.genai import types as genai_types
except ImportError:
    genai = None
    genai_types = None

load_dotenv()

logger = logging.getLogger("ZIOS_BRAIN")

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


def _resolve_model_name() -> str:
    raw = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
    return raw.strip() if isinstance(raw, str) and raw.strip() else DEFAULT_GEMINI_MODEL


def _resolve_api_key() -> Optional[str]:
    env_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if isinstance(env_key, str) and env_key.strip():
        return env_key.strip()
    if settings is not None:
        cfg_key = getattr(settings, "GOOGLE_API_KEY", None)
        if isinstance(cfg_key, str) and cfg_key.strip():
            # Respeita ambiente limpo quando chave não existe no processo
            if "GEMINI_API_KEY" not in os.environ and "GOOGLE_API_KEY" not in os.environ:
                return None
            return cfg_key.strip()
    return None


def _create_genai_client(api_key: Optional[str]) -> Any:
    if not api_key or genai is None:
        return None
    try:
        return genai.Client(api_key=api_key)
    except Exception as exc:
        logger.warning("Falha ao inicializar cliente google-genai: %s", exc)
        return None


GEMINI_MODEL_NAME = _resolve_model_name()
GEMINI_CLIENT = _create_genai_client(_resolve_api_key())
GEMINI_AVAILABLE = GEMINI_CLIENT is not None

if GEMINI_AVAILABLE:
    logger.info("Gemini (%s) carregado no ZiosBrain via google-genai.", GEMINI_MODEL_NAME)
elif genai is None:
    logger.warning("SDK google-genai não instalado. ZiosBrain em modo determinístico de espera.")
else:
    logger.warning("Chave GEMINI_API_KEY/GOOGLE_API_KEY ausente. ZiosBrain em modo determinístico de espera.")


class ZiosBrain:
    """Interface Neural estabilizada para o ZIOS com suporte a histórico e modos."""

    def __init__(self, memory: Any, client: Any = None, model_name: Optional[str] = None):
        self.memory = memory
        self.model_name = (
            model_name.strip()
            if isinstance(model_name, str) and model_name.strip()
            else _resolve_model_name()
        )
        if client is not None:
            self.client = client
        else:
            api_key = _resolve_api_key()
            self.client = _create_genai_client(api_key)
        self.ai_enabled = self.client is not None

    def think(self, user_input: str, context: Optional[Dict[str, Any]] = None) -> str:
        safe_input = "" if user_input is None else str(user_input)
        user_id = context.get("user_id", "anonymous") if context else "anonymous"
        mode = context.get("mode", "geral") if context else "geral"
        session_history = context.get("session_history", []) if context else []

        memories = self.memory.recall(safe_input)

        # Gera o prompt dinâmico com contexto completo
        liquid_prompt = get_liquid_prompt(
            memories=memories,
            user_input=safe_input,
            user_id=user_id,
            mode=mode,
            session_history=session_history,
        )

        if not self.ai_enabled or self.client is None:
            return "⚡ Motor neural em modo de espera. Verifique a configuração de GEMINI_API_KEY."

        try:
            # Chamada oficial google-genai com system_instruction + conteúdo do usuário
            if genai_types is not None:
                config: Any = genai_types.GenerateContentConfig(
                    system_instruction=liquid_prompt,
                    temperature=0.7,
                    max_output_tokens=1024,
                )
            else:
                config = {
                    "system_instruction": liquid_prompt,
                    "temperature": 0.7,
                    "max_output_tokens": 1024,
                }

            response = self.client.models.generate_content(
                model=self.model_name,
                contents=safe_input,
                config=config,
            )
            text = getattr(response, "text", None)
            if isinstance(text, str) and text.strip():
                return text
            return f"Sistema em modo de contingência. Mensagem recebida: '{safe_input[:100]}'"
        except (AttributeError, TypeError):
            # Fallback para cliente sem suporte ao parâmetro config
            try:
                full_prompt = f"{liquid_prompt}\n\nUSUÁRIO: {safe_input}\n\nZIOS:"
                response = self.client.models.generate_content(
                    model=self.model_name,
                    contents=full_prompt,
                )
                text = getattr(response, "text", None)
                if isinstance(text, str) and text.strip():
                    return text
                return f"Sistema em modo de contingência. Mensagem recebida: '{safe_input[:100]}'"
            except Exception as e2:
                logger.error("Gemini fallback também falhou: %s", e2)
                return f"Sistema em modo de contingência. Mensagem recebida: '{safe_input[:100]}'"
        except Exception as e:
            logger.error("Erro no ZiosBrain.think: %s", e)
            return f"Sistema em modo de contingência. Mensagem recebida: '{safe_input[:100]}'"
