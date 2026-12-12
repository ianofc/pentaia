# iris/core/sattr_logic.py

import calendar
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import logging
import math
import os
import re
from typing import Any, Dict, List, Optional

import feedparser
import requests  # Adicionado: necessário para _fetch_api_news

try:
    from google import genai
except ImportError:
    genai = None

try:
    from pytrends.request import TrendReq
except ImportError:
    TrendReq = None

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*args, **kwargs):
        return False

load_dotenv()

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"

# --- ARQUITETURA DE LOGS PENTAIA ---
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("IRIS_OMEGA_GEMINI")


class IRIS_Physics:
    """
    Algoritmos matemáticos para predição de tração de rede.
    Implementa decaimento newtoniano para relevância temporal.
    """

    @staticmethod
    def calculate_momentum(
        source_authority: float,
        position: int,
        age_hours: float = 0.0,
        gravity: float = 1.8,
    ) -> float:
        # Fórmula: (Peso da Fonte * (15 - Posição)) / (IdadeEmHoras + 2.0) ** gravidade
        # Garante que o que é novo e de fonte forte domine o feed, mantendo compatibilidade
        # com chamadas existentes quando age_hours não é informado (padrão 0.0).
        safe_authority = max(0.0, float(source_authority))
        safe_position = max(0, int(position))
        safe_age = max(0.0, float(age_hours))
        safe_gravity = max(0.1, float(gravity))
        decay = math.pow(safe_age + 2.0, safe_gravity)
        momentum = (safe_authority * (15 - safe_position)) / decay
        return round(max(momentum, 0.1), 4)


class SATTR:
    """
    IRIS - SATTR (Systemic Algorithm for Real-time Trends & Resonance).
    Edição Gemini: Inteligência Híbrida de Varredura Espectral.
    """

    def __init__(self):
        # 1. Conexão com o Núcleo Neural (Gemini via SDK oficial google-genai)
        self.api_key = (os.getenv("GEMINI_API_KEY") or "").strip() or None
        self.model_name = (os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
        self.client = None
        self.ai_enabled = False

        if self.api_key and genai is not None:
            try:
                self.client = genai.Client(api_key=self.api_key)
                self.ai_enabled = True
                logger.info("Nó de Visão Gemini (%s): Sincronizado.", self.model_name)
            except Exception as e:
                logger.warning("Falha ao inicializar cliente Gemini: %s. Operando em modo de visão padrão.", e)
                self.client = None
                self.ai_enabled = False
        elif genai is None:
            logger.warning("SDK google-genai indisponível. Operando em modo de visão padrão.")
        else:
            logger.warning("Nó Gemini indisponível (GEMINI_API_KEY ausente). Operando em modo de visão padrão.")

        # 2. Configuração de Sensores Globais
        self.pytrends = None
        if TrendReq is not None:
            try:
                self.pytrends = TrendReq(hl='pt-BR', tz=180, retries=3, backoff_factor=1)
            except Exception as e:
                logger.warning("Sensor Pytrends indisponível na inicialização: %s", e)

        self.sources = {
            "G1": {"url": "https://g1.globo.com/rss/g1/", "weight": 1.4},
            "GOOGLE": {"url": "https://news.google.com/rss?hl=pt-BR&gl=BR&ceid=BR:pt-419", "weight": 1.2},
            "REUTERS": {"url": "https://www.reutersagency.com/feed/?best-topics=world-news&format=xml", "weight": 1.5}
        }
        self.api_sources = {
            "hackernews": "https://hn.algolia.com/api/v1/search?tags=front_page",
            "reddit": "https://www.reddit.com/r/worldnews/top.json?t=day&limit=10"
        }

    @staticmethod
    def _estimate_age_hours(published: Any = None, published_parsed: Any = None) -> float:
        """Estima a idade em horas de um item publicado com fallback seguro para 0.0."""
        now_utc = datetime.now(timezone.utc)
        published_dt: Optional[datetime] = None

        if published_parsed is not None:
            try:
                ts = calendar.timegm(published_parsed)
                published_dt = datetime.fromtimestamp(ts, tz=timezone.utc)
            except Exception:
                published_dt = None

        if published_dt is None and isinstance(published, datetime):
            published_dt = published if published.tzinfo else published.replace(tzinfo=timezone.utc)
        elif published_dt is None and isinstance(published, str) and published.strip() and published.strip().upper() != "N/A":
            raw = published.strip()
            try:
                published_dt = parsedate_to_datetime(raw)
            except Exception:
                try:
                    published_dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                except Exception:
                    published_dt = None

            if published_dt is not None and published_dt.tzinfo is None:
                published_dt = published_dt.replace(tzinfo=timezone.utc)

        if published_dt is None:
            return 0.0

        delta_hours = (now_utc - published_dt.astimezone(timezone.utc)).total_seconds() / 3600.0
        return round(max(0.0, delta_hours), 4)

    def _get_gemini_resonance(self, topic: str) -> str:
        """
        Ressonância Neural: Pergunta ao Gemini o porquê da trend.
        Elimina a necessidade de scrapers lentos de conteúdo.
        """
        if not self.ai_enabled or self.client is None:
            return "Monitoramento de pulso ativo via SATTR padrão."

        prompt = (
            f"Analise o assunto: '{topic}'. "
            "Forneça um contexto de uma única frase, sem introduções, "
            "explicando o impacto imediato disso para o Brasil ou o mundo hoje."
        )
        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt,
            )
            text = getattr(response, "text", None)
            if isinstance(text, str) and text.strip():
                return text.strip()
            return "Tendência identificada e sob monitoramento proativo."
        except Exception as e:
            logger.warning("Falha na ressonância Gemini para '%s': %s", topic, e)
            return "Tendência identificada e sob monitoramento proativo."

    def _fetch_api_news(self) -> List[Dict[str, Any]]:
        items = []
        # Hacker News API
        try:
            hn = requests.get(self.api_sources["hackernews"], timeout=4)
            if hn.status_code == 200:
                for hit in hn.json().get("hits", [])[:5]:
                    title = hit.get("title") or hit.get("story_title")
                    link = hit.get("url") or hit.get("story_url") or "https://news.ycombinator.com/"
                    if title:
                        items.append({"source": "HackerNews", "title": title, "link": link, "published": hit.get("created_at", "N/A")})
        except Exception as e:
            logger.warning(f"Falha API HackerNews: {e}")

        # Reddit JSON API
        try:
            headers = {"User-Agent": "lyv-iris/1.0"}
            rd = requests.get(self.api_sources["reddit"], timeout=4, headers=headers)
            if rd.status_code == 200:
                children = rd.json().get("data", {}).get("children", [])
                for child in children[:5]:
                    data = child.get("data", {})
                    title = data.get("title")
                    link = data.get("url") or f"https://reddit.com{data.get('permalink', '')}"
                    if title:
                        published_iso = datetime.fromtimestamp(data.get("created_utc", 0), tz=timezone.utc).isoformat()
                        items.append({"source": "Reddit", "title": title, "link": link, "published": published_iso})
        except Exception as e:
            logger.warning(f"Falha API Reddit: {e}")

        return items

    def _to_camel_hashtag(self, text: str) -> str:
        """Determinismo de Hashtag: Garante a identidade visual solicitada."""
        clean = re.sub(r'[^\w\s]', '', text)
        words = clean.split()
        if not words:
            return "#PentaIA"
        semantic_words = [w for w in words if len(w) > 2]
        base_words = semantic_words[:4] if semantic_words else words[:4]
        while len(base_words) < 4:
            base_words.append(["Lyv", "Trend", "Agora", "Brasil"][len(base_words)])

        tag = "".join(word.capitalize() for word in base_words[:4])
        return f"#{tag}" if tag else "#PentaIATrendAgoraBrasil"

    def perform_scan(self) -> Dict[str, Any]:
        """
        Varredura de Espectro Total.
        Cruza intenção de busca (Search) com fatos (RSS) e processa via Gemini.
        """
        logger.info("Iniciando varredura IRIS-OMEGA Século XXII...")
        raw_pool = []

        # 1. SENSOR PRIMÁRIO: Google Hot Trends
        if self.pytrends is not None:
            try:
                df = self.pytrends.trending_searches(pn='brazil')
                for i, row in df.head(10).iterrows():
                    raw_pool.append({
                        "topic": row[0],
                        "pos": i,
                        "auth": 2.0,  # Maior autoridade: intenção direta
                        "age_hours": 0.0,
                        "cat_suggest": "Tendência de Busca",
                        "link": f"https://www.google.com/search?q={row[0].replace(' ', '+')}"
                    })
            except Exception as e:
                logger.warning(f"Sensor Pytrends em modo cooldown: {e}")

        news_items: List[Dict[str, Any]] = []

        # 2. SENSOR SECUNDÁRIO: RSS Multicamada
        for name, info in self.sources.items():
            try:
                feed = feedparser.parse(info["url"])
                for i, entry in enumerate(feed.entries[:5]):
                    title = entry.title.split(' - ')[0]
                    published_raw = getattr(entry, "published", "N/A")
                    published_parsed = getattr(entry, "published_parsed", None)
                    age_hours = self._estimate_age_hours(published_raw, published_parsed)
                    news_items.append({
                        "source": name,
                        "title": title,
                        "link": entry.link,
                        "published": published_raw
                    })
                    raw_pool.append({
                        "topic": title,
                        "pos": i,
                        "auth": info["weight"],
                        "age_hours": age_hours,
                        "cat_suggest": f"Notícia {name}",
                        "link": entry.link
                    })
            except Exception:
                continue

        # 3. APIs externas de notícias reais
        news_items.extend(self._fetch_api_news())

        # 4. FILTRAGEM, RESSONÂNCIA E PONTUAÇÃO
        processed = []
        seen_tags = set()

        for item in raw_pool:
            hashtag = self._to_camel_hashtag(item["topic"])
            if hashtag in seen_tags:
                continue
            seen_tags.add(hashtag)

            # Cálculo de Momentum Gravitacional com decaimento temporal real
            score = IRIS_Physics.calculate_momentum(
                item["auth"],
                item["pos"],
                age_hours=item.get("age_hours", 0.0),
            )

            # Ressonância Neural (Gemini)
            # Só acionamos o Gemini para os top 12 para economizar cota e ganhar performance
            context = self._get_gemini_resonance(item["topic"]) if len(processed) < 12 else "Pulso validado."

            topic_words = [w.lower() for w in re.findall(r"\w+", item["topic"]) if len(w) > 3]
            related_news_count = 0
            if topic_words:
                for n in news_items:
                    title_l = str(n.get("title", "")).lower()
                    if any(w in title_l for w in topic_words[:4]):
                        related_news_count += 1
            related_posts_count = max(1, int(score * 35) + (related_news_count * 3))

            processed.append({
                "id": hashlib.md5(hashtag.encode()).hexdigest()[:10],
                "hashtag": hashtag,
                "topic": item["topic"],
                "category": self._detect_category(item["topic"]),
                "context": context,
                "related_posts_count": related_posts_count,
                "related_news_count": related_news_count,
                "link": item["link"],
                "momentum": score,
                "confidence": "High" if item["auth"] > 1.3 else "Standard"
            })

        # Ordenação por Momentum (Explosividade)
        final_trends = sorted(processed, key=lambda x: x["momentum"], reverse=True)

        return {
            "status": "synchronized",
            "engine": "IRIS-OMEGA-GEMINI-2.2",
            "timestamp": datetime.now().isoformat(),
            "stats": {
                "raw_captured": len(raw_pool),
                "neural_resonance": self.ai_enabled
            },
            "google_trends": final_trends,
            "news": news_items[:20]
        }

    def _detect_category(self, text: str) -> str:
        """IA Heurística para categorização instantânea (Frontend Badges)."""
        text = text.lower()
        if any(w in text for w in ['vasco', 'gol', 'futebol', 'campeão', 'vitoria', 'flamengo', 'palmeiras']):
            return "Esportes"
        if any(w in text for w in ['mercado', 'dólar', 'ações', 'economia', 'investimento', 'selic']):
            return "Economia"
        if any(w in text for w in ['ia', 'tech', 'apple', 'foguete', 'software', 'chip', 'celular']):
            return "Tecnologia"
        if any(w in text for w in ['governo', 'lula', 'senado', 'política', 'stf', 'eleição']):
            return "Política"
        if any(w in text for w in ['filme', 'série', 'bbb', 'show', 'música', 'atriz', 'carnaval']):
            return "Cultura"
        return "Geral"
