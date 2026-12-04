"""Windows-native topic filtering for the web utility workflow."""

import logging
import re
import unicodedata
from collections import Counter
from contextlib import asynccontextmanager
from typing import Annotated

import numpy as np
import openvino as ov
from fastapi import FastAPI, Request
from openvino import opset8 as ops
from pydantic import BaseModel, Field, StringConstraints


WORDS = re.compile(r"[^\W_]+")
UTILITY_TERMS = (
    "calculat", "convert", "format", "validat", "checker", "counter", "estimato", "generat",
    "parser", "compare", "sort", "compress", "resize", "extract", "preview", "analy",
    "계산", "변환", "검증", "생성", "정리", "추출", "압축", "비교", "분석", "편집", "미리 보기",
)
SERVER_TERMS = (
    "requires a backend", "requires a server", "server side only", "requires a database",
    "백엔드 필수", "서버 필수", "서버가 필요", "데이터베이스 필수",
)
NonemptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class TopicRef(BaseModel):
    slug: NonemptyText
    title: NonemptyText


class Topic(TopicRef):
    description: str = ""


class FilterRequest(BaseModel):
    topic: Topic
    generatedTopics: list[TopicRef] = Field(default_factory=list)


class Verdict(BaseModel):
    duplicate: bool
    suitable: bool
    device: str


def words(value):
    return WORDS.findall(unicodedata.normalize("NFKC", value).casefold())


def trigrams(value):
    return Counter(value[index:index + 3] for index in range(len(value) - 2))


def similarity(left, right):
    if min(len(left), len(right)) < 6:
        return 0.0
    overlap = (trigrams(left) & trigrams(right)).total()
    return 2 * overlap / (len(left) + len(right) - 4)


def topic_features(query):
    topic = query.topic
    slug = "".join(words(topic.slug))
    title = "".join(words(topic.title))
    exact = False
    closest = 0.0
    for previous in query.generatedTopics:
        previous_slug = "".join(words(previous.slug))
        previous_title = "".join(words(previous.title))
        if (slug and slug == previous_slug) or (title and title == previous_title):
            exact = True
            break
        closest = max(closest, similarity(slug, previous_slug), similarity(title, previous_title))

    text = " ".join(words(f"{topic.title} {topic.slug} {topic.description}"))
    utility = any(term in text for term in UTILITY_TERMS)
    needs_server = any(term in text for term in SERVER_TERMS)
    return np.array([[exact, closest, utility, needs_server]], dtype=np.float32)


class NpuFilter:
    def __init__(self):
        features = ops.parameter([1, 4], np.float32, name="topic_features")
        # The two scores are duplicate likelihood and browser-only utility suitability.
        weights = ops.constant(np.array([[1, 0], [1, 0], [0, 1], [0, -1]], dtype=np.float32))
        scores = ops.matmul(features, weights, False, False)
        model = ov.Model([scores], [features], "utility_topic_filter")
        self.compiled = ov.Core().compile_model(model, "NPU")
        self.devices = self.compiled.get_property("EXECUTION_DEVICES")
        if not self.devices or any(not device.startswith("NPU") for device in self.devices):
            raise RuntimeError(f"Expected Intel NPU, got {self.devices}")

    def scores(self, features):
        result = self.compiled.create_infer_request().infer({0: features})
        return next(iter(result.values()))[0]

    def filter(self, query):
        duplicate, suitable = self.scores(topic_features(query))
        return Verdict(duplicate=bool(duplicate >= 0.87), suitable=bool(suitable >= 0.5), device=self.devices[0])


@asynccontextmanager
async def lifespan(app):
    app.state.topic_filter = NpuFilter()
    scores = app.state.topic_filter.scores(np.array([[0, 0, 1, 0]], dtype=np.float32))
    if not np.allclose(scores, [0, 1]):
        raise RuntimeError(f"NPU startup inference produced unexpected scores: {scores}")
    logging.getLogger("uvicorn.error").info("OpenVINO startup inference passed on %s", app.state.topic_filter.devices)
    yield


app = FastAPI(title="Web Utility NPU Filter", lifespan=lifespan)


@app.get("/healthz")
def health(request: Request):
    return {"status": "ok", "devices": request.app.state.topic_filter.devices}


@app.post("/filter", response_model=Verdict)
def filter_topic(query: FilterRequest, request: Request):
    return request.app.state.topic_filter.filter(query)
