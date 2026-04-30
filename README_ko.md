<div align="center">

# Mnemosyne

**Agent-native cognitive infrastructure**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-green.svg)](https://python.org)
[![Status: v1.0.0rc1](https://img.shields.io/badge/Status-v1.0.0rc1-orange.svg)](#)

[English](README.md) · [中文](README_zh.md) · [한국어](README_ko.md)

</div>

---

## Mnemosyne 란

agent가 지난 몇 개월간 나눈 대화, 내린 결정, 쌓인 선호도를 진정으로 "기억"하게 하는 일에 아직 표준 답이 없다.

agent가 더 오래되고, 더 깊이 있는 작업을 맡게 되면서(며칠에 걸친 프로젝트, 여러 세션에 걸친 보조, 당신의 업무 방식과 깊게 맞춰진 파트너), "메모리 = 디버깅 불가능한 블랙박스"는 천장이 되어버린다.

Mnemosyne의 접근 방식은 이렇다: "agent의 메모리"를 **기반 시설**로 설계하자 — git, SQLite, 컴파일러처럼 단단한 기초처럼. 어떤 제품의 "메모리 기능"이 아니라, 모든 agent가 연결할 수 있고, 제어할 수 있고, 오류 시 정확하게 진단받을 수 있는 기층이다.

이것이 바로 **agent-native cognitive infrastructure**다 — 메모리는 더 이상 블랙박스 속의 신비로운 상태가 아니라, agent와 당신이 공유하는, 읽을 수 있고 수정할 수 있고 감사할 수 있는 인지적 기초다.

---

## 왜 Mnemosyne 인가

메모리를 "기반 시설"의 자격이 있도록 하려면, 먼저 기반 시설과 기능의 차이를 분명히 해야 한다. 기능은 구현 세부사항을 숨길 수 있고, 플랫폼과 묶일 수 있으며, "어차피 작동하면 된다"일 수 있다. 기반 시설은 다르다 — 검사받을 수 있어야 하고, 교체할 수 있어야 하고, 감사받을 수 있어야 하고, 옮겨질 수 있어야 한다. 다음 세 가지 설계 선택이 Mnemosyne의 "기반 시설" 성질을 결정한다.

### 🧬 메모리는 소스 코드

대부분의 메모리 시스템은 메모리를 데이터베이스에 숨긴다 — 볼 수 없고, 바꿀 수 없고, 되돌릴 수 없다. Mnemosyne은 반대다: **메모리는 소스 코드다**.

각 메모리는 Markdown 파일이며, 7개의 통일된 접두사를 따른다(`user-` / `project-` / `tool-` / `topic-` / `person-` / `org-` / `event-`). 매번 쓰기, 업데이트, 병합은 하나의 git commit이고, 커밋 메시지는 규범화된 접두사를 사용한다. 당신과 agent는 같은 소스를 공유한다 — 당신은 `.md` 파일을 직접 열어 수정할 수 있고, agent는 다음번 읽을 때 그것을 본다. agent가 쓴 내용은 당신이 `git diff`로 검토할 수 있다. 분기, 되돌리기, 병합 같은 공학 실제는 모두 기본으로 사용 가능하다.

메모리는 이제 블랙박스가 아니라, 당신이 완전히 제어하는 코드 저장소다. **이것이 기반 시설의 첫 번째 기준이다: 읽을 수 있고, 수정할 수 있고, 감사할 수 있다.**

### 🔬 덮어쓰기 대신 Supersede

대부분의 메모리 시스템은 업데이트와 함께 덮어쓴다: 오늘 agent에게 "나는 송유기를 좋아해"라고 말하면, 어제 말한 "나는 XXX를 좋아해"를 금방 잊는다. Mnemosyne은 다르다 — 새 메모리와 옛 메모리를 **연결한다**.

옛 버전은 사라지지 않으며, 취소선 형식으로 원본 파일에 남아 있고, 포인터를 통해 후속자를 가리킨다. 언제든지 "이 메모리는 오늘날까지 어떻게 진화했을까?"를 물을 수 있다 — 시스템은 교체 체인을 따라 최초 쓰기까지 재생하며, 모든 단계에 시간, 출처, 신뢰도가 있다.

이 단순해 보이는 설계는 한 가지 핵심 능력을 가져온다: **agent가 틀렸을 때, "모델이 헛소리한 것"과 "메모리가 정말 그렇게 기록된 것"을 구분할 수 있다.** 후자는 어느 쓰기, 언제, 어디서 나왔는지 정확하게 정위할 수 있다. **이것이 기반 시설의 두 번째 기준이다: 히스토리 보존, 디버깅 가능.**

### 🌗 소스는 Markdown, 파생 레이어는 재구축 가능

저장소를 새 기계로 clone하고 재구축 명령을 한 번 실행하면 — SQLite 인덱스, 벡터 캐시, 계층 캐시가 초 단위로 재생성된다. 이유는 간단하다: **이것들은 모두 git에 없다**.

많은 메모리 시스템은 데이터베이스를 권위로 삼고, 파일을 내보내는 것은 부산물일 뿐이다. Mnemosyne은 반대다: Markdown이 권위이고, 모든 파생 레이어는 일회용이고, 버릴 수 있으며, 재구축할 수 있다. 일관성 검사 명령은 이 불변식을 강하게 검증한다 — 파생 레이어와 소스가 불일치할 때, 문제는 항상 파생 레이어에 있다.

이점은 분명하다: 이사, 백업, 협업, 감사 — 당신은 그 `.md` 파일만 챙기면 된다. 데이터베이스 내보내기/가져오기의 번거로움이 없고, 여러 기계 간 형식 불일치의 위험이 없고, 인덱스 손상으로 메모리를 잃을 가능성이 없다. **이것이 기반 시설의 세 번째 기준이다: 재구축 가능, 이식 가능, 플랫폼에 종속되지 않음.**

---

## 핵심 기술과 혁신

세 가지 "구현" 선택이 Mnemosyne을 기반 시설로 만든다. 다음 세 가지 능력은 그것을 **실제로 좋은** 기반 시설로 만든다 — 단지 것들을 저장할 뿐인 파일 캐비닛이 아니라, agent가 진정으로 사용할 수 있는 인지적 기초.

### 적응형 검색 — 다중 신호 융합 + 감사 가능한 결정

**기술 스택**: BM25 (SQLite FTS5, `unicode61 + remove_diacritics` 토크나이저) + 벡터 유사도 (TF-IDF / sentence-transformers / OpenAI embeddings, 셋 중 선택, 플러그형) + 접근 핫니스 (sigmoid × recency 감쇠) + 관계 그래프 확장 (`derived_from` / `references` / `supersedes` 엣지를 따라가는 감쇠 가중 BFS) + 선택적 LLM 심판 (litellm, model-agnostic).

Mnemosyne는 사용자가 검색 전략을 고르게 하지 않는다 — **agent 자신이 고르고, 한 번 실행하고, 스스로 결과를 진단하고**, 필요할 때 재시도한다:

- **1단계: 전략 선택** (O(1) 휴리스틱) — 시간 표현이 있는 쿼리는 `recent`; 짧은 키워드 쿼리는 `bm25`; 그 외에는 `hybrid` (BM25 / 벡터 / 핫니스의 가중 융합).
- **2단계: 실행 + 진단** — 한 번 실행한 뒤 네 가지 구조화된 신호를 계산: `zero` (결과 없음), `few` (희소), `flat` (상위 점수가 뭉쳐 있음), `healthy` (그 외).
- **3단계: 신호별 업그레이드**:
  - `zero` — 필터가 너무 엄격할 가능성, predicate를 풀고 hybrid 재실행; 그래도 비면 `recent`로 폴백
  - `few` — 신호가 희소, 관계 그래프 BFS를 한 칸 더 (감쇠 적용)
  - `flat` — 상위 몇 개가 점수상 구분이 안 됨, LLM 심판을 호출해 top-K 재정렬; 모델 미설정 시 원래 순서 유지
  - `healthy` — 그대로 반환

가중치와 임계값 (`hybrid` 가중치, `auto_ratio_threshold`, `relation_decay` 등) 은 모두 `[retrieval]` config 에서 관리되며, 기본값은 30 query × 127 seed entry 내부 벤치마크에서 A/B sweep을 거쳤다.

**모든 결정은 `RetrievalResult.metadata`에 기록된다** — `initial_strategy` / `escalated` / `escalation_path` / `final_strategy` / `confidence` / `total_latency_ms` 가 모두 남는다. 검색은 더 이상 블랙박스가 아니라 재현 가능하고 감사 가능한 과정이다.

**"한 번 더 생각하기"가 agent를 느리게 만들지 않는 이유** — 이는 agentic 검색에 대한 가장 현실적인 우려다: 진단+업그레이드는 좋아 보이지만, 매 쿼리마다 LLM 호출이 끼면 agent는 멈춰버린다. Mnemosyne의 전략:

- **빠른 경로는 전부 로컬**: BM25 (SQLite FTS5)는 단일 네이티브 쿼리로 1ms 미만; TF-IDF 벡터는 numpy 메모리에서 계산; 핫니스는 SQL 상의 스칼라 연산. 셋 다 네트워크가 필요 없다.
- **진단 자체가 O(1)**: 결과 길이 검사와 상위 두 개 점수 비교만, 추가 검색 비용 없음.
- **업그레이드는 필요할 때만 발동, 항상 거치는 경로가 아니다**: `healthy`는 즉시 반환; `zero` / `few` 의 업그레이드도 로컬 작업 (SQLite 재실행 + 관계 그래프 BFS), 네트워크 호출 없음.
- **LLM 심판은 `flat` 신호 AND 모델이 설정된 경우에만 작동** — LLM이 없으면 `flat` 경로는 원래 순서 유지로 단락되어 지연 비용 0; LLM이 있어도 top-K (기본 5) 만 재정렬하므로 토큰 비용이 매우 작다.
- **메타데이터 캐싱**: 항목별 tier 토큰 수, 관계 그래프 인접성, FTS5 스키마 초기화 모두 지연 캐싱; 핫 경로는 재초기화하지 않는다. `fts.connect()` 에는 다중 source 동시 쓰기 시 SQLite setup race를 막기 위한 per-path Python 락도 추가되어 있다.
- **관측 가능**: `total_latency_ms`가 매 결과의 metadata에 들어 있어, 어느 경로가 느린지 한눈에 보인다.

**평가 베이스라인** (30 query × 127 seed entries 내부 벤치마크):

| 전략 | recall@5 | MRR | mean_ms |
|---|---|---|---|
| BM25 | 0.60 | 0.32 | 0.5 |
| Hybrid | 0.60 | 0.32 | 0.5 |
| Recent | 0.27 | 0.00 | 0.6 |
| **Auto (ratio=0.83)** | **0.60** | **0.32** | **2.0** |

Auto의 평균 2ms 오버헤드에는 이미 진단과 가끔 발생하는 관계 그래프 확장이 포함되어 있다. **최적 고정 전략과 recall / MRR이 동등** — 이는 예상된 결과다. Auto의 가치는 **실제 쿼리 분포의 엣지 케이스** (결과 없음 / 필터 너무 엄격 / 점수 근접) 에서 안정적으로 받아낼 수 있다는 데 있으며, 고정 전략은 이런 케이스에서 실패한다.

**확장점**: 사용자 정의 전략은 `@register_strategy("name")` 데코레이터로 등록; Predicate 프로토콜 (`runtime_checkable`) 은 `(result: dict) -> bool` 형태의 필터 조합을 받아들이며, `SourceIs` / `PathContains` / `After` / `MinConfidence` 가 내장되어 있다.

### 어떤 신호든 메모리가 될 수 있다 — 하나의 프로토콜로 모든 소스 연결

메모리는 사람이 수동으로 쓴 것만 와야 하는 게 아니다. 화면에 뭐가 보이는지, 터미널에서 뭐가 실행되는지, agent 자신이 뭘 했는지 — 이것들은 모두 오래 기억할 가치가 있는 신호다. 하지만 신호 출처마다 새로 시작하면: 캡처, 중복 제거, 템플릿화, 쓰기 — 바퀴를 계속 다시 만든다.

Mnemosyne은 최소 프로토콜을 제시한다: 신호 출처는 "Observation"(하나의 구조화된 관찰)을 생성할 책임만 진다. 남은 것 — 소스 간 중복 제거, 소스별 콘텐츠 렌더링, 대상 파일 파싱, 주 파이프라인에 쓰기, 인덱싱, 관계 그래프 유지 — 은 통일된 Sink + Daemon이 처리한다.

결과는: **새 신호 출처를 쓰는 것은 단 30줄의 코드만 필요하다**. 화면 캡처, 채팅 추출, 이메일 크롤러, 메트릭 스트림 — 모두 같은 파이프라인으로 흘러가, 같은 중복 제거, 검색, 히스토리 추적을 누린다.

> 화면 캡처 부분은 OpenChronicle의 어깨를 빌렸다 — macOS의 접근성 트리 캡처가 매우 성숙하고, 우리의 형제 패키지 `mnemosyne-source-mac`이 그들의 Swift 바이너리를 직접 포함했다. **차이점은**: OpenChronicle은 화면 신호를 자신의 독립적인 인덱스와 도구 안에 가두었다. Mnemosyne은 화면을 수많은 신호 출처 중 하나로 본다. 모든 신호는 같은 파이프라인을 통과하고, 같은 검색과 취증 능력을 누린다.

**기본 프라이버시**: 화면 캡처 바이트는 꺼져 있다 — 기본적으로 구조화된 접근성 텍스트 스트림만 흘러간다. 이 기본값은 4곳에서 명시되어 있어, "사용자가 껐다고 생각했지만 사실 켜져 있다"는 실패 양식을 피한다.

### 포렌식 수준의 히스토리 — agent가 틀렸을 때, 왜 그런지 찾아낸다

대부분의 메모리 시스템은 agent가 틀렸을 때, 당신은 LLM 환각을 탓할 수밖에 없다. Mnemosyne은 당신에게 세 가지 디버깅 관점을 준다:

**한 메모리의 출처 체인을 추적한다.** 쿼리를 주면, 시스템이 현재 가장 관련 있는 메모리를 찾고, 교체 체인을 따라 최초 쓰기까지 재생한다 — 모든 단계에 시간, 출처, 신뢰도가 있다. 당신은 금방 알 수 있다: "이것은 agent가 지난주 화면 캡처에서 추출한 것이고, 그 이후 아무도 안 바꿨다" 혹은 "이 항목은 이미 세 번 업데이트로 덮어씌워졌고, 원본은 반대였다".

**임의 시점의 상태로 돌아간다.** git 히스토리를 통해, 시스템은 과거의 어떤 시점이든 전체 메모리 저장소를 정확하게 재구축할 수 있다 — "당시 대충 이랬던 것 같다"가 아니라, 바이트 정확한 스냅샷이다.

**파생 관계를 따라 생성 과정을 재생한다.** 한 메모리는 다른 메모리의 파생, 참조 또는 후속일 수 있다. entry id를 주면, 시스템은 이런 관계를 따라 순회하고, 그것의 전체 "혈통"을 재생한다.

**이 세 관점의 공동 가치**: agent가 구식이거나 잘못된 답을 줄 때, 당신은 더 이상 "어디서 들었을까" 추측하는 게 아니라, 구체적인 쓰기 연산, 출처, 시점으로 바로 정위한다. 메모리 저장소는 더 이상 틀린 답에는 LLM을 때릴 수밖에 없는 블랙박스가 아니다 — 코드 저장소처럼 디버깅 가능하고 감사 가능하다.

---

## 빠른 시작

### 옵션 1: 수동 설정

```bash
git clone https://github.com/xinzhuwang-wxz/Mnemosyne.git
cd Mnemosyne

# 제로 설정(TF-IDF + BM25, API key 불필요)
pip install -e .

# 추천(벡터 검색 + LLM 추출 + MCP)
pip install -e ".[all]"

# 자동으로 ~/.mnemosyne/ + git 저장소 + SQLite 생성
mnemosyne status

# 첫 번째 메모리 쓰기
mnemosyne write --path "user-preferences.md" \
                --content "사용자는 간결한 답변을 선호함" \
                --description "커뮤니케이션 선호"

# 검색
mnemosyne search "간결"
```

### 옵션 2: Claude Code 원클릭 실행

아래 텍스트를 [Claude Code](https://claude.ai/claude-code)에 직접 붙여넣으세요:

```
Clone https://github.com/xinzhuwang-wxz/Mnemosyne, install it, and register
mnemosyne-mcp as an MCP server in my Claude Desktop config. Then walk me through
using it to remember decisions we make in this conversation.
```

Claude Code가 자동으로 clone, 설치, MCP 설정을 하고, 대화 내에서 메모리 도구를 호출하는 방법을 시연한다.

### 옵션 3: 당신이 Agent라면

저장소를 작업 디렉터리로 clone하고, `pip install -e .`를 실행한 뒤, `mnemosyne-mcp`를 MCP server로 등록하거나, Python SDK로 직접 연결하라. 제대로 연결하면, 메모리는 당신의 인지 루프의 일부가 된다 — 세션을 시작할 때 bootstrap을 한 번 호출해서 컨텍스트를 얻고, 기억할 가치 있는 결정이 나오면 기록하고, 의심스러운 답변을 내기 전에 한 번 why를 해서 출처를 추적한다 — 이것들은 모두 사용자의 입 열기를 기다릴 필요가 없다.

**저장소 주소:** `https://github.com/xinzhuwang-wxz/Mnemosyne`

---

## v2.0 — Agent 네이티브 자동 메모리

Claude Code 사용자를 위한 가장 간단한 설정:

```bash
pip install mnemosyne
mnemosyne setup-claude-code
```

이게 전부다. Mnemosyne은 이제 Claude Code의 세션 생명주기에 연결된다:
- 대화 시작: bootstrap 컨텍스트 자동 주입
- 매 대화 턴: 노트 추가, 임계값 도달 시 α 증류 자동 트리거
- 세션 종료: 최종 α 증류 + 배출

Python SDK 사용자를 위한 방법:

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()  # v1 저장소 자동 마이그레이션; 스케줄러 등록

with m.session(agent_id="my-agent") as s:
    boot = s.bootstrap()  # system prompt에 주입
    for turn in agent.loop():
        s.observe_turn(content=turn.text)
    # 종료 시 α 자동 배출; β dream은 스케줄러가 24시간마다 실행
```

세 가지 저장 레이어:
- `user/` — 프로젝트 공통 선호 설정 (`m.remember(..., layer="user")`)
- `projects/<slug>/` — 프로젝트별 사실 기록 (세션 노트에서 자동 증류)
- `sessions/<sid>/` — 추가 전용 대화 로그 (7일 후 정리)

세 가지 쓰기 게이트: 권한 화이트리스트 · gitleaks 비밀 스캐너 ·
신뢰도 임계값. 모든 쓰기는 `~/.mnemosyne/.events.jsonl`에 이벤트를 기록한다.

`mnemosyne doctor`로 진단 덤프를 확인할 수 있다.
전체 설계는 `docs/superpowers/specs/2026-04-30-mnemosyne-v2-design.md`를 참조하라.

---

## 아키텍처 개요

```
~/.mnemosyne/
  config.toml                ← 설정(모델, 전략, 신호 출처)
  index.db                   ← SQLite + FTS5(파생 레이어; git에 없음)
  .git/                      ← 자동 초기화
  .relations.json            ← 관계 그래프(git에 있음)
  memory/
    .index.md                ← 200줄 상한 목록 인덱스(agent 필독)
    user-*.md                ← 7 접두사 평면 네임스페이스
    project-*.md / tool-*.md / topic-*.md / person-*.md / org-*.md
    event-YYYY-MM-DD.md      ← 일일 요약(혼합 출처)
    .tiers/                  ← 요약 캐시(파생 레이어; git에 없음)
  sources/<name>/raw/        ← 신호 출처 전용 원본 아카이브(git에 없음)
```

몇 가지 핵심 불변식:

- git에 들어가는 것은 모두 Markdown 텍스트, 바이너리와 데이터베이스 없음
- 모든 SQLite / 캐시 / 인덱스는 Markdown에서 초 단위로 재구축 가능
- 파일 쓰기는 원자적(`os.replace`), 중간 쓰기 상태는 절대 나타나지 않음
- 신호 출처의 전용 원본 데이터(가능할 수 있는 화면 캡처 바이트 포함)는 git에 들어가지 않음

완전성은 한 명령으로 검증할 수 있다: `mnemosyne fsck`는 5가지 일관성 검사를 실행하고, 모든 불일치는 즉시 경고하고 복구 제안을 준다.

---

## CLI

```
write read list status                       (CRUD)
search [--strategy auto|bm25|hybrid|recent]
       [--source-filter X] [--max-tokens N] [--expand-relations N]
fsck export reindex                          (저장소 불변식)
diff commit log                              (git 래퍼)
bootstrap expand                             (token 예산 컨텍스트)
why as-of relate                             (취증 + 관계)
extract compact warm-tiers                   (지능: 추출 / 압축 / 캐시 예열)
sources list|health|start|stop               (신호 출처)
screen --watch                               (macOS 화면 캡처; 형제 패키지)
migrate from-openchronicle PATH              (OC 저장소 이주)
migrate from-hermes PATH                     (Hermes 저장소 이주)
eval                                         (검색 기준)
```

전체 참조: `mnemosyne <cmd> --help`.

---

## MCP — 모든 도구 호출 가능한 Agent와 연결

```bash
mnemosyne-mcp                                # stdio(기본, Claude Desktop / Cursor 용)
mnemosyne-mcp --transport streamable-http    # HTTP(원격 agent 용)
```

8가지 도구: `list_memories`, `read_memory`, `search`, `recent_activity`, `get_context`, `write_memory`, `supersede_memory`, `why`.

---

## 기술 스택

- **저장소**: Markdown 파일 + SQLite + **FTS5 BM25** 전문 인덱스(`source` / `confidence` / `superseded` 열 확장 포함)
- **검색**: FTS5 BM25 + TF-IDF 벡터(기본 로컬, API key 없음) / sentence-transformers / OpenAI embeddings(플러그인 가능) + 열도 점수(sigmoid × 신근도) + 선택적 LLM 심판(적응형 라우팅의 "상위 몇 개 분리 안 됨" 업그레이드 경로)
- **LLM 연결**: litellm(모델 무관 — Anthropic / OpenAI / DeepSeek / Ollama / 모든 litellm 호환 제공자)
- **버전 관리**: 네이티브 git, commit prefix 강제 규범화(`memory: add` / `supersede` / `compact` / `source` / `batch`)
- **프로토콜**: MCP(Model Context Protocol, Anthropic)

---

## License

MIT. [LICENSE](LICENSE) 참조.
