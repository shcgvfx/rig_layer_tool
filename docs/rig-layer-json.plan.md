# Rig Layer JSON Tool — 설계와 구현

작성일: 2026-12-04. 대상: Maya 2027 (Python 3.13.9, PySide6 6.8.3).

이 문서는 구현된 동작만 적는다. 사용 조건, 검증 결과, 실행 방법은 `README.md` / `README.ko.md` 에 있다.

## 1. 목적과 범위

- 기존 스크립트 `skeleton/build_fk_ik_reverse_from_skeleton.py`, `controller/build_controls_from_scene_reference.py`, `constraint/constraint_json.py` 는 **수정하지 않고 import 하지도 않는다**.
- `rig_layer_tool/rig_layers/` 패키지가 레이어 단위 JSON export/import, 체크박스 선택, staged Apply, 행 단위 Pose 적용 선택을 제공한다.
- 적용은 저널로 되돌릴 수 있다. 노드 삭제 기능은 없다.

## 2. JSON 스키마

### 2.1 파일 구성

레이어마다 파일 하나 + 매니페스트. 파일 이름은 `<layer id>.json` 이다. 탭이 깊어질수록 한 파일이 커지는 문제를 피하고, 부분 export 와 diff 가 자연스럽다.

```
<rig>_layers/
  manifest.json
  L01.json
  L02.json
  L03.json
```

### 2.2 manifest.json

```json
{
  "format": "mca_rig_layers_manifest",
  "version": 1,
  "rig": {},
  "profile": "generic_biped",
  "roots": {
    "envelop": "|CHARACTER_RIG_GRP|ENVELOP_GRP",
    "skeleton": "|CHARACTER_RIG_GRP|SKELETON_GRP",
    "system": "|CHARACTER_RIG_GRP|SYSTEM_GRP",
    "controls": "|CHARACTER_RIG_GRP|CONTROLS_GRP"
  },
  "layers": [
    {"id": "L02", "file": "L02.json", "tab": 1, "scope": "skeleton",
     "requires": [], "rows": 87, "kinds": ["joint", "transform"]}
  ]
}
```

`roots` 는 루트 키 → 씬 경로 매핑이며, 특정 씬 이름·노드 이름을 코드에 고정하지 않는다. `rig` 는 다이얼로그 export 가 채우지 않으므로 빈 객체로 남는다. `layers` 항목은 `layer_summary` 가 만든 값이다.

### 2.3 layer 파일

```json
{
  "format": "mca_rig_layer",
  "version": 1,
  "id": "L02",
  "tab": 1,
  "scope": "skeleton",
  "requires": [],
  "name_policy": {"suffixes": {}},
  "note": "",
  "roots": {"skeleton": "|CHARACTER_RIG_GRP|SKELETON_GRP"},
  "kinds_requested": ["joint", "transform"],
  "rows": [
    {
      "id": "joint:skeleton:root_drv_jnt|L_hip_drv_jnt",
      "kind": "joint",
      "ref": {"root": "skeleton", "name": "L_hip_drv_jnt", "type": "joint",
              "rel": "root_drv_jnt|L_hip_drv_jnt"},
      "parent": "joint:skeleton:root_drv_jnt",
      "structure": {"locks": {"translateX": true}, "user_attrs": []},
      "values": {"translate": [0, 0, 0], "rotate": [0, 0, 0],
                 "scale": [1, 1, 1], "jointOrient": [0, 0, 0]},
      "source": {"tool": "capture"}
    }
  ]
}
```

`roots` 는 이 레이어의 행이 실제로 참조하는 루트 키만 담는다. `kinds_requested` 는 캡처가 요청한 kind 목록이며, 이 필드가 없는 파일은 구버전이라 행이 빠져 있을 수 있다.

행에서 직렬화되는 필드는 `id`, `kind`, `ref`, `parent`, `structure`, `values`, `source` 뿐이다. `status`, `reason`, `use`, `pose`, `path` 는 실행 중 상태이고 파일에 쓰이지 않는다.

### 2.4 행(row) 공통 규칙

1. **신원(`ref`)은 절대 DAG 경로가 아니다.** `root` 키 + 네임스페이스를 뗀 짧은 이름 + 노드 타입 + 루트 상대 경로(`rel`)로 저장한다. 해석 순서는 루트 상대 경로 정확 일치 → 루트 아래 유일한 리프 이름 → alias → 모호. 모호하면 자동 선택하지 않고 `ambiguous` 로 보고한다.
2. **`structure` 와 `values` 를 분리한다.** `structure` = 부모, 잠금, 커스텀 어트리뷰트, 셰이프, 제약/IK/연결/드리븐 키 정의. `values` = TRS + `jointOrient`. `values` 는 행의 `Pose` 체크가 켜졌을 때만 적용되고, 꺼 두면 구조만 적용되고 씬의 포즈는 그대로다. `Pose` 의 기본값은 켜짐이다.
3. **`jointOrient` 는 1급 필드다.** 조인트 방향을 로컬 rotate 가 아니라 `jointOrient` 로 옮기는 리그에서는 TRS 만 저장하면 재적용 시 포즈가 달라진다.
4. **덮어쓰지 않는다.** 대상 플러그가 잠겼거나 이미 입력 연결이 있으면 행 상태를 `blocked` 로 두고 사유를 표시한다. 스키마에 `force` 는 없다.
5. **`status` 는 저장된 진실이 아니라 해석 결과다.** `pending`, `ok`, `missing`, `ambiguous`, `blocked`, `dependency_missing`, `unsupported`, `pose_changed`.
6. **`requires` 는 레이어 의존성이다.** Apply 는 `requires` 뿐 아니라 행이 참조하는 노드 간선까지 보고 레이어를 정렬한다.
7. **`source` 는 출처 기록이다.** 캡처 도구, 또는 어댑터가 변환한 원본 포맷·버전·파일명.

### 2.5 kind별 payload

| kind | `structure` | `values` |
|---|---|---|
| `joint` | `locks`, `user_attrs`, `parent_ref` 또는 `parent_boundary` | `translate`, `rotate`, `scale`, `jointOrient` |
| `transform` | `joint` 과 같음 | `translate`, `rotate`, `scale` |
| `controller` | `joint` 과 같음 + `shapes`(커브 셰이프) | `translate`, `rotate`, `scale` |
| `locator` | `joint` 과 같음 + `local_scale`, `override_color` | `translate`, `rotate`, `scale` |
| `mesh` | `joint` 과 같음 + `shapes`(포인트, 연결, UV 세트, 하드/소프트 엣지, 셰이딩, 디스플레이) | `translate`, `rotate`, `scale` |
| `constraint` | `type`, `name`, `destination`, `parent`, `targets[]`(`ref`, `weight` 또는 `weight_source`, `offsets`), `axes`, `outputs[]`, `settings`, `offset_policy` | 없음 |
| `ik_handle` | `solver`, `name`, `start`, `end`, `parent`, `curve`, `effector`, `attrs`, `pole_vector`, 루트 밖 핸들이면 `path` | 없음 |
| `connection` | `source`(`ref` + `attr`), `destination`(`ref` + `attr`) | 없음 |
| `driven_key` | `driver`(`ref` + `attr`), `driven`(`ref` + `attr`), `curve_type`, `keys[]`, `pre_infinity`, `post_infinity` | 없음 |
| `utility` | `path`, `type`, `name`, `parent`, `attrs` | 없음 |
| `skin` | `name`, `geometry`, `influences[]`, `weights` | 없음 |
| `channels` | `node_kind`, `rotate_order`, `visibility`, `segment_scale_compensate`, `inherits_transform`, `limits`(Limit 부모 12개 → 각각 3값), `locks`(잠긴 플러그 이름) | 없음 |

`channels` 행은 `ref` 가 필수이고 노드를 만들지 않는다. Limit 값은 12개 부모 compound 가 아니라 36개 리프 속성으로 읽고 쓴다. Enable 부모 compound 는 `setAttr(type='bool')` 가 실패하고 `getAttr` 가 중첩 시퀀스를 돌려주기 때문이다. `locks` 는 잠그기만 하고 풀지 않으며, 잠금 적용은 `pose` 와 무관하다.

`utility` 와 `skin` 행은 `ref` 가 없다. `utility` 는 루트 밖 의존성 노드를 절대 경로로 저장하고, `skin` 은 `skinCluster` 를 이름으로 저장한다. `constraint` payload 의 `offset_policy` 는 캡처 시 `stored` 로 고정된다.

### 2.6 이름 정책과 alias

프로필 `rig_layers/profiles/generic_biped.json` 의 키:

- `roots` — 루트 키 → 씬 경로. 기본값은 빈 문자열이고 다이얼로그에서 씬으로 채운다.
- `suffixes` — 접미사 표. `Register selection` 이 그대로 레이어의 `name_policy` 에 기록한다.
- `aliases` — 역할명 별칭. `Resolver` 가 노드 해석에 쓴다.
- `strip_numeric_suffix` — `true` 면 이름 끝 숫자를 뗀 이름으로 비교한다.
- `excludes` — 정규식 목록. 프로필에 들어 있지만 툴은 읽지 않는다.

`name_policy` 는 레이어 파일에 기록되지만 적용 단계에서 읽지 않는다. 기록용 데이터다. 프로필은 편집 가능한 데이터이며 캡처 기본값이 아니다.

### 2.7 기존 포맷 어댑터 (읽기 전용)

| 원본 포맷 | 처리 |
|---|---|
| `maya_skeleton_constraints` v1 | 읽기 전용 import → `constraint` / `controller` 행. `use=True`. `source` 에 원본 포맷·버전·파일명을 기록 |
| `maya_three_group_constraints` v1 | 읽기 전용 import. 원본 매핑이 검증되지 않았으므로 변환 행은 `use=False` + 경고 사유 |

어댑터는 원본 파일을 쓰지 않는다. 두 포맷은 서로 다르고 새 스키마와도 섞지 않는다.

## 3. 모듈 구조

```
rig_layer_tool/
  run.py                    진입점 (Maya Script Editor, 명령줄)
  rig_layers/
    __init__.py             __version__, banner, source_stamp, reload_tool,
                            ensure_fresh, launch, show, install_shelf
    core/
      __init__.py
      schema.py             행/레이어/매니페스트 dataclass, 직렬화, 검증, format/version 검사
      identity.py           ref 해석, alias, 모호 판정
      capture.py            씬 → 행
      apply.py              행 → 씬, 순서, 단일 undo 청크, 롤백
      diff.py               행 요약, 매트릭스 스냅샷, 포즈 델타 (읽기 전용)
      journal.py            JSONL 저널, 되돌리기
      scene.py              maya.cmds / maya.api.OpenMaya 어댑터
      store.py              레이어 파일 + 매니페스트, 원자적 쓰기
      testing.py            FakeScene, maya_scene_stub
      kinds/
        __init__.py         kind 레지스트리, Context
        nodes.py            joint, transform, controller, locator, mesh
        rig.py              constraint, ik_handle, connection, driven_key
        skin.py             skin
        utility.py          utility
        channels.py         channels
      adapters/
        __init__.py
        common.py           제약 레코드 → 행 공통 변환
        constraint_json_v1.py
        three_group.py
    ui/
      __init__.py
      dialog.py             메인 다이얼로그
      registration.py       선택 등록/해제 규칙 (Qt 와 Maya 를 쓰지 않음)
    shelf/
      __init__.py
      install_shelf.py      sys.path 보정 + 셸프 버튼 추가/갱신/제거
    profiles/
      generic_biped.json
```

규칙:

- `core` 는 UI 를 모른다. `ui` 는 `core` 만 호출한다.
- `maya` 는 `core/scene.py` 가 지연 import 하므로, 패키지를 Maya 밖에서 import 해도 안전하다.
- `adapters` 는 기존 스크립트를 import 하지 않고 JSON 만 읽는다.
- `diff.snapshot_matrices` 와 `diff.pose_report` 는 다이얼로그가 쓰지 않고 검증 스크립트만 쓴다. 다이얼로그가 쓰는 것은 `diff.row_summary` 다.

## 4. UI 구조

메인 다이얼로그 하나, 탭 4개. 탭은 같은 스키마의 서로 다른 레이어 집합을 보여주는 뷰다.

| 탭 | 표시 kind |
|---|---|
| 1 Joint | `joint`, `transform` |
| 2 Joint + Controller | + `controller` |
| 3 + Constraint / IK / Locator | + `locator`, `constraint`, `ik_handle`, `connection`, `utility` |
| 4 + Driven key / Aux mesh | + `driven_key`, `mesh`, `skin`, `channels` |

레이아웃:

- 상단: `Journal & backup folder` 입력창 + `Browse...`
- 루트 표: 열 `Root key` / `Scene path`. 버튼 `Add root from selection`, `Remove root`, `Load profile...`. 최대 높이 132 이고 더 많으면 스크롤한다.
- 탭 영역: 좌측 레이어 트리(열 `Use` / `Layer` / `Scope` / `Rows` / `Requires` / `Status`), 우측 행 테이블(열 `Use` / `Pose` / `Kind` / `Name` / `Type` / `Detail` / `Status` / `Reason`). 탭마다 `Apply this tab only`. 트리는 `Layer` 열만 Stretch 이고 나머지는 ResizeToContents 다.
- 옵션 체크박스 5개를 2열 그리드로 놓는다: `Save a scene copy before Apply`, `Register selection with its children`, `Create missing boundary parents`, `Create missing parent groups`, `Skip rows that fail instead of rolling back`. 한 줄에 늘어놓으면 창 최소 폭이 2499px 가 된다.
- 버튼 줄 세 개와 하단 로그. 로그 최대 높이는 150 이고 고정폭 글꼴을 쓴다(계획 텍스트가 열 정렬을 쓰기 때문이다).

버튼:

- Capture 줄: `Register selection`, `Unregister selection`
- Export 줄: `Export checked`, `Export all`, `Export layer`
- Apply 줄: `Import layers...`, `Preview`, `Apply`, `Apply next step`, `Show plan`, `Revert...`
- Constraints 줄: `Release (zero)`, `Release (disconnect)`, `Restore constraints`
- Constraints 줄 오른쪽 끝: `Remove layer`, `Refresh`, `Close`

창 기본 크기는 1280×760 이고 최소 폭은 1210 이다. 체크박스 수(5)는 레이아웃 정리에서 바뀌지 않았고, 버튼은 해제 방식 분리로 24개에서 25개가 됐다.

조작 의미:

- 체크 해제 또는 `Delete` 키 = **대기 목록에서만 제거**. 씬은 변하지 않는다.
- `Preview`, `Show plan` 은 씬을 변경하지 않는다. 계획 버튼은 전체 계획 하나뿐이고, 탭별 계획은 `show_plan(tab)` 메서드로만 남는다.
- `Release (zero)` = 체크한 레이어의 체크한 `constraint` 행의 타깃 가중치를 전부 0 으로 쓴다. 제약 노드와 출력 연결은 그대로 둔다.
- `Release (disconnect)` = 같은 행의 제약 출력을 구동 대상에서 떼어 낸다. 가중치는 그대로 둔다.
- `Restore constraints` = 되돌리지 않은 해제 저널 중 가장 최근 하나만 되돌린다. 저널 헤더에 방식이 기록되므로 버튼 하나로 두 방식을 모두 되돌린다. 한 번 더 누르면 그 앞의 해제로 넘어간다. `Apply next step` 의 단계 기록은 건드리지 않는다.
- `Apply` = 체크된 유효 행만, 의존성 순서로, undo 청크 하나로 적용.
- `Apply next step` = 레이어 파일 하나씩, 의존성 순서로. 단계마다 저널이 따로 남는다.
- 탭 Apply = 그 탭에 있는 체크된 레이어와 행만 한 번에.
- `Export checked` / `Export all` / `Export layer` 는 누를 때 폴더를 고른다. 고른 폴더는 그 export 에만 쓰고 `Journal & backup folder` 필드는 바꾸지 않는다. 취소하면 아무것도 쓰지 않고, 선택 창은 마지막 export 폴더에서 시작한다. 내보낼 것이 없으면 폴더를 묻지 않고 알림만 띄운다.
- `Remove layer` 는 목록에서만 뺀다. 씬과 export 된 파일은 그대로다.
- 노드 삭제 기능은 없다.

## 5. 셸프 구조

`rig_layers/shelf/install_shelf.py`:

1. 패키지 부모 폴더를 `sys.path` 에 없으면 추가한다(멱등).
2. 셸프 탭 `safe_rig_tools` 를 얻거나 만들고 `RigLayers` 버튼을 추가한다. 이미 있으면 제자리에서 명령만 갱신한다.
3. 버튼 명령은 자기 완결이어야 한다. 세션이 바뀌면 `sys.path` 가 초기화될 수 있으므로 명령 안에서 경로를 보정한 뒤 import 한다.

```python
import sys; p = r'<rig_layer_tool folder>'
if p not in sys.path: sys.path.insert(0, p)
import rig_layers; rig_layers.launch()
```

`launch()` 는 `ensure_fresh()` 로 디스크의 소스가 바뀌었는지 확인하고, 바뀌었으면 `sys.modules` 에서 `rig_layers*` 를 모두 지운 뒤 다시 import 한다. 그래서 소스가 바뀌면 열려 있던 다이얼로그는 닫히고 로드해 둔 레이어를 잃는다.

노출 함수: `install()`, `uninstall()`, `remove_shelf()`, `status()`, `command_string()`, `ensure_path()`.

## 6. 캡처·적용 흐름과 롤백 정책

**캡처**: `Register selection` 이 아웃라이너 선택을 루트에 매핑하고, 탭마다 `DEFAULT_KINDS` 의 kind 로 `capture_paths` 를 호출한다. 선택이 어떤 루트에도 들지 않으면 루트 키를 만들어 넣는다. 루트마다 탭 레이어 뒤에 `channels` 레이어(`S4_<root>_channels`)를 `('channels',)` kind 로 따로 캡처해 덧붙이고, 이어서 제약 전용 레이어(`S3_<root>_constraints`)를 `('constraint',)` kind 로 캡처해 덧붙인다. 같은 노드가 두 선택 그룹에 들면 한 번만 기록한다. 캡처는 씬을 변경하지 않는다.

제약 레이어는 같은 루트의 탭 3 레이어(`S3_<root>`)에 `ik_handle` kind 가 있을 때만 그 레이어를 `requires` 로 갖는다. 제약은 IK 핸들이 이미 푼 노드를 구동하므로 핸들보다 뒤에 적용되어야 하고, 이 간선이 없으면 제약 레이어가 먼저 돌 수 있다. `constraint` 는 노드를 만드는 kind 이므로 `STATE_ONLY_KINDS` 에 넣지 않는다. 넣으면 의존성 인덱스에서 빠지고 정렬이 무너진다.

**Export**: 내보낼 레이어와 행을 정하고, 누를 때 고른 폴더에 레이어 파일과 매니페스트를 원자적으로 쓴다. 씬을 변경하지 않는다.

**Import**: `Import layers...` 가 고른 JSON 을 순서대로 읽는다. 읽지 못한 파일은 보고하고 건너뛴다. `manifest.json` 은 레이어가 아니므로 건너뛴다. 루트 매핑은 레이어 파일의 `roots` 에서, 구버전이면 같은 폴더의 `manifest.json` 에서 가져와 루트 표에 없는 키만 넣는다.

**적용 순서**:

1. `order_layers` — `requires` 와 행이 참조하는 노드 간선으로 레이어를 위상 정렬한다. 서로를 참조하는 두 레이어는 정렬할 수 없으므로 입력 순서를 유지한다.
2. `_base_order` — 행을 kind 순서(`APPLY_ORDER`), 루트 상대 깊이, id 순으로 정렬한다.
3. `_order_by_refs` — 부모와 참조 대상이 먼저 만들어지도록 실행 전체를 행 단위로 다시 정렬한다. 레이어 단위로 정렬하면 서로를 필요로 하는 두 레이어에서 한쪽을 잃는다. 참조 순환은 풀지 않고 기본 순서를 유지한다. `channels` 처럼 노드를 만들지 않는 행은 간선이 없어서 부모를 기다리는 행보다 먼저 통과하므로, 정렬 결과의 뒤로 따로 보낸다. 이 행은 플러그를 잠그므로 아직 값을 써야 하는 행보다 먼저 오면 안 된다. `constraint` 행도 같은 규칙으로 뒤로 밀고, `order_layers` 의 `ready.sort` 와 순환 폴백에도 같은 규칙(`_adds_relations_only`)을 쓴다. 최종 결과를 다시 배열하지는 않는다. 핸들 행이 존재하지 않는 제약을 참조하게 만들어 더 나빠지기 때문이다.

**롤백 정책**: 기본값은 `on_error='skip'` 이다. 적용 중 예외가 나면 그 행만 `blocked` 로 보고하고 건너뛰며 나머지 행은 그대로 적용된다. `Skip rows that fail instead of rolling back` 을 끄면(`on_error='rollback'`) 예외 시 `end_undo()` + `undo_last()` 로 트랜잭션 전체를 되돌리고 저널에 reverted 표시를 남긴 뒤 예외를 다시 올린다. 어느 경우든 적용은 `begin_undo(TRANSACTION)` 한 청크다.

**저널**: 변경은 씬에 반영되기 전에 JSONL 로 먼저 기록된다. `Revert...` 는 저널을 역순으로 되돌린다. 이미 되돌린 저널은 다시 되돌릴 수 없고, 씬이 저널과 다르면 강제 확인을 받는다.

**제약 해제와 복구**: 해제는 저널 op 두 종류만 쓴다. 가중치는 `attr`(before = 해제 전 값, after = 0.0), 구동 연결과 출력 연결은 `disconnect` 다. `nodeState` 는 쓰지 않는다. 씬 어댑터는 `constraint_weight_plugs(node, kind)` 로 가중치 플러그를, `constraint_output_links(node)` 로 `(출력 플러그, 목적지 플러그)` 쌍을 준다. 출력은 `constraintTranslateX` 같은 리프 단위이고, 양쪽 끝은 긴 이름으로 돌려준다(연결 조회는 짧은 이름을 준다).

`Release (zero)` 는 가중치가 다른 노드에 구동되면 그 연결을 먼저 끊는다. 구동되는 플러그는 쓸 수 없기 때문이다. 그래서 한 제약의 op 순서는 `[disconnect(W), attr(W)]` 가 되고, 역순으로 되돌리면 값이 먼저 복원된 뒤 다시 연결된다. `Release (disconnect)` 는 출력 연결만 끊고 가중치는 건드리지 않는다.

해제 대상은 체크한 레이어의 `kind == 'constraint'` 이면서 `Use` 가 켜진 행뿐이다. 각 행의 `ref` 를 `Resolver` 로 해석하고, 해석된 노드가 실제로 제약 타입일 때만 대상으로 삼는다. 타깃도 출력도 없는 제약은 "nothing to release", 이미 해제된 제약은 "already released" 로 보고하고 건너뛴다. pole vector 제약은 IK 핸들 행에 속하므로 `constraint` 행이 아니다. 해제는 `release_constraints` kind 와 `mode` 를 저널 헤더에 기록하므로 `Restore constraints` 는 Apply 저널과 섞이지 않고 해제 저널만 찾는다.

모든 op 는 씬을 바꾸기 **전에** 기록한다. 그 뒤 쓰기가 실패하면 씬에 없는 op 가 저널에 남으므로 `verify` 가 불일치를 보고하고, `Restore constraints` 는 강제 여부를 묻는다.

**적용 후 검증**: 적용 단계는 씬을 다시 측정하지 않는다. `Refresh` 와 `Preview` 가 상태를 다시 계산해 보여준다.

## 7. 기존 스크립트·포맷과의 관계

- 두 빌드 스크립트와 `constraint_json.py` 는 수정하지 않는다.
- 새 툴은 이들을 import 하지 않는다. 필요하면 JSON 만 읽는다.
- 기존 `maya_skeleton_constraints`, `maya_three_group_constraints` 포맷은 각각 별도 어댑터로만 다룬다.
