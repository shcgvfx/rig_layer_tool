# Rig Layer JSON Tool — 분석 및 설계

작성일: 2026-12-04. 대상: Maya 2027 (Python 3.13.9, PySide6 6.8.3).

## 1. 목적과 범위

- 기존 스크립트 `skeleton/build_fk_ik_reverse_from_skeleton.py`, `controller/build_controls_from_scene_reference.py`, `constraint/constraint_json.py`는 **수정하지 않는다**.
- 새 툴은 `rig_layer_tool/rig_layers/` 패키지로 만들고, 레이어 단위 JSON export/import, 체크박스 선택, staged Apply, pose 변경 확인을 제공한다.
- 이 문서는 **설계만** 다룬다. 구현 코드와 Maya 조작은 포함하지 않는다.

## 2. 기존 스크립트 분석 (읽기 전용)

### 2.1 skeleton/build_fk_ik_reverse_from_skeleton.py (344줄)

스켈레톤 루트 하나에서 FK/IK 조인트 복제본, 리버스 풋 조인트, IK 핸들을 만든다.

| 항목 | 내용 | 근거 |
|---|---|---|
| 고정 루트 | `CHARACTER_ROOT = '|CHARACTER_RIG_GRP'` | :13 |
| 고정 기본값 | `DEFAULT_SKELETON_GROUP` = CHARACTER_RIG_GRP 하위 SKELETON_GRP | :14 |
| 입력 | 스켈레톤 루트, 접미사(기본 `_drv_jnt`), 접두사 | Dialog(:283) |
| 역할 판별 | 이름 정규식 — 발(`ankle/ball/toe`), 팔다리 체인 | :49-105 |
| 팔 역할명 | `scapula, shoulder, elbow, wrist` | :83 |
| 계획 데이터 | `(chains, layouts, groups)` 반환 | :132-171 |
| 리버스 풋 | 9개 역할 + 부모 관계, 발 길이 비율(0.45/0.3/0.2)로 위치 계산 | :107-130 |
| IK 핸들 | 다리 RP(hip→ankle) + SC(ankle→ball) + SC(ball→toe), 팔 RP(shoulder→wrist) | :235-247 |
| 조인트 방향 | 로컬 rotate를 `jointOrient`로 옮기고 `rotate`를 0으로 | :258-261 |
| 검증 | 생성 직후 + 전체 빌드 후 두 차례 월드 매트릭스 비교(상대 1e-5) | :217-226, :270-278 |
| 롤백 | undo 청크만 열고, 실패 시 자동 롤백 없이 사용자 Undo에 의존 | :194, :279 |

### 2.2 controller/build_controls_from_scene_reference.py (1914줄)

컨트롤러 계층(`<prefix>CONTROLS_GRP`)과 절차적 커브 셰이프, placement/offset/ctl 삼중 구조, 스위치, PV, 스파인 스플라인 IK, 제약, FK/IK 블렌드, 가시성, 힐 롤 드리븐 키를 만든다.

| 항목 | 내용 | 근거 |
|---|---|---|
| 고정 기본값 | `|CHARACTER_RIG_GRP|SKELETON_GRP`, `|CHARACTER_RIG_GRP|SYSTEM_GRP` | :26-34 |
| 팔 역할명 | `shoulder` | :76-79, :318, :698 |
| 제외 규칙 | twist/roll, eyes/mouth/teeth/theeth/chin, finger `_0` 끝, 리프 조인트 | :52-54, :447-463 |
| 계획 데이터 | `plan()` → `(top, controls, pivots)`. `controls`는 dict 리스트 | :298-537 |
| 2차 계획 | `set_switch_relationships()`가 계획에 교차 제약을 추가 | :756 |
| 롤백 | 실패 시 `closeChunk` + `cmds.undo()` 후 재발생 (완전 롤백) | :1376-1378 |
| 이름 규칙 | `<name>_placement` / `_offset` / `_ctl`, GLOBAL은 `_PLACEMENT_GRP` / `_OFFSET_GRP` / `_CTL` | :905-909 |
| 셰이프 | `make_curve(style, size)` 절차적 스타일 13종, `make_lollipop`, `make_pv_aim_shape`, 색상 9/21/17 | :539-648 |
| 스위치 | `IK_FK_Switch` double 0..1 기본 1 keyable, 라벨 메시, `reverse` 노드 | :961-963, :1519-1521, :1766-1774 |
| 블렌드 | `joint_blend_links` → parentConstraint + 가중치 연결, 오른쪽 hip은 rotateY 제외 | :400-424, :1482, :1491 |
| 스파인 | 관절 통과 커브 생성, `ikSplineSolver`, 커브 `skinCluster` | :104-128, :1070-1077 |
| IK | 이름+side+limb+`rp` 매칭, 관절 체인 매칭 재사용/생성, pole vector 멱등 처리 | :665-741, :1651-1663 |
| 드리븐 키 | 힐 롤 3키(-45/-45, 0/0, 45/0), 기존 입력 있으면 거부 | :1620-1637 |
| 노드 해석 | `_resolve_descendant(root, reference)`: 정확 경로 → 리프 이름 → 경로 접미사, 모호하면 `None` | :1385-1402 |

### 2.3 범용성을 막는 지점

1. **역할명 하드코딩.** 스크립트 1과 2 모두 팔 역할명을 `shoulder`로 고정한다(:83, :76-79). 다른 이름으로 명명된 리그에서는 팔 체인 탐색이 실패한다.
2. **그룹 루트 하드코딩.** `CHARACTER_RIG_GRP` 전제(:13, :26-34). 다른 루트 이름이면 즉시 실패한다.
3. **접미사 의존.** `_drv_jnt`, `_FK_jnt`, `_IK_jnt`, `_rev_jnt`가 고정이라 접미사만 바꿔도 재작업이 필요하다.
4. **전부 아니면 전무.** 부분 빌드, 부분 되돌리기, 레이어 단위 선택이 없다.
5. **롤백 정책 불일치.** 스크립트 1은 부분 생성 상태를 남기고, 스크립트 2는 전체 롤백한다.
6. **형태 가정.** Y-up, 양발 보행, `L_`/`R_` 좌우, 팔다리 4개 체인만 가정한다.

### 2.4 그대로 재사용할 자산 (읽기 전용 참조)

- `_resolve_descendant`(:1385-1402) — 새 툴의 노드 해석 기본 골격.
- `plan()`의 `controls` dict 필드 구조 — 컨트롤러 레이어 행의 payload 모델.
- `constraint/constraint_json.py` v1 레코드(`type/targets/axes/settings/offsets`, `offsetPolicy`, `verifyPose`) — 제약 레이어 행과 어댑터.
- `_verify_constraint_binding`(:1404), `resolve_built_node`(:1152), `verify_constraint`(:1162) — 적용 후 검증.

## 3. JSON 스키마

### 3.1 파일 구성

레이어마다 파일 하나 + 매니페스트. 탭이 깊어질수록 한 파일이 커지는 문제를 피하고, 부분 export와 diff가 자연스럽다.

```
<rig>_layers/
  manifest.json
  L01_envelop_joints.json
  L02_skeleton_joints.json
  L03_system_joints.json
  L04_controllers.json
  L05_constraints_ik.json
  L06_drivenkeys_misc.json
```

### 3.2 manifest.json

```json
{
  "format": "mca_rig_layers_manifest",
  "version": 1,
  "rig": {"name": "hero", "maya": "2027", "units": "cm", "up": "Y"},
  "profile": "generic_biped",
  "roots": {
    "envelop": "|CHARACTER_RIG_GRP|ENVELOP_GRP",
    "skeleton": "|CHARACTER_RIG_GRP|SKELETON_GRP",
    "system": "|CHARACTER_RIG_GRP|SYSTEM_GRP",
    "controls": "|CHARACTER_RIG_GRP|CONTROLS_GRP"
  },
  "layers": [
    {"id": "L02", "file": "L02_skeleton_joints.json", "tab": 1, "scope": "skeleton",
     "requires": [], "rows": 87, "kinds": ["joint", "transform"]}
  ]
}
```

`roots`는 프로필 기본값을 덮어쓰는 값이며, 특정 씬 이름·노드 이름을 코드에 고정하지 않는다.

### 3.3 layer 파일

```json
{
  "format": "mca_rig_layer",
  "version": 1,
  "id": "L02",
  "tab": 1,
  "scope": "skeleton",
  "requires": [],
  "name_policy": {"suffix": "_drv_jnt", "aliases": {}},
  "rows": [
    {
      "id": "joint:skeleton:root_drv_jnt|L_hip_drv_jnt",
      "kind": "joint",
      "ref": {"root": "skeleton", "name": "L_hip_drv_jnt", "type": "joint",
              "rel": "root_drv_jnt|L_hip_drv_jnt"},
      "parent": "joint:skeleton:root_drv_jnt",
      "structure": {
        "locks": {"translateX": true},
        "custom_attrs": [],
        "connections": []
      },
      "values": {"translate": [0, 0, 0], "rotate": [0, 0, 0],
                 "scale": [1, 1, 1], "jointOrient": [0, 0, 0]},
      "source": {"tool": "capture", "maya_pid": null}
    }
  ]
}
```

### 3.4 행(row) 공통 규칙

1. **신원(`ref`)은 절대 DAG 경로가 아니다.** `root` 키 + 네임스페이스 제거 짧은 이름 + 노드 타입 + 루트 상대 경로(`rel`)로 저장한다. 해석 순서는 `_resolve_descendant`와 같다: 상대 경로 정확 일치 → 루트 아래 유일한 리프 이름 → alias → 모호. 모호하면 자동 선택하지 않고 `ambiguous`로 보고한다.
2. **`structure`와 `values`를 분리한다.** `structure` = 부모, 잠금, 커스텀 어트리뷰트 정의, 연결, 제약/IK/SDK 정의. `values` = TRS + `jointOrient`. 기본 import는 `structure`만 적용하고, `values`는 행의 pose 체크가 켜졌을 때만 적용한다. 이것이 "import 후 pose 변경 여부 확인"의 핵심이다.
3. **`jointOrient`는 1급 필드다.** 스크립트 1이 로컬 rotate를 `jointOrient`로 옮기고 rotate를 0으로 만들기 때문에(:258-261), TRS만 저장하면 재적용 시 포즈가 달라진다.
4. **덮어쓰지 않는다.** 대상 플러그가 잠겼거나 이미 입력 연결이 있으면 행 상태를 `blocked`로 두고 사유를 표시한다. `force`는 스키마에 두지 않는다.
5. **`status`는 저장된 진실이 아니라 해석 결과다.** `ok | missing | ambiguous | blocked | dependency_missing | pose_changed`.
6. **`requires`는 레이어 의존성이다.** 탭 깊이와 별개로, Apply는 의존성 위상 순서로 처리한다.
7. **`source`는 출처 기록이다.** 캡처 도구, 또는 어댑터가 변환한 원본 포맷과 원본 파일명.

### 3.5 kind별 payload

| kind | payload 요점 |
|---|---|
| `joint` | `parent`, `values.jointOrient`, 잠금, 커스텀 어트리뷰트 |
| `transform` | 그룹/플레이스먼트/오프셋 등 비조인트 트랜스폼 |
| `controller` | `shapes[]`(`degree`, `periodic`, `knots`, `points`, `display`), 커스텀 어트리뷰트, `values` |
| `locator` | `localScale`, `overrideColor` |
| `constraint` | `type`, `destination`, `targets[]`(`ref`, `weight` 또는 `weight_source`, `offsets`), `axes`, `settings`, `offset_policy` |
| `ik_handle` | `solver`, `start_joint`, `end_joint`, `effector`, `parent`, `attrs`(`ikBlend`, `snapEnable`, `sticky`, `priority`, `weight`), `pole_vector`, `spline` |
| `connection` | `source`, `destination` (플러그 단위) |
| `driven_key` | `driver`, `driven`, `curve_type`, `keys[]`(`driver_value`, `value`, 탄젠트), `pre_infinity`, `post_infinity` |
| `mesh` | 보조 메시. 기본은 `values` + 커스텀 어트리뷰트만, 지오메트리는 제외(옵션) |

`constraint` payload는 `constraint/constraint_json.py` v1 필드명을 그대로 써서 어댑터 변환이 단순해지도록 한다.

### 3.6 이름 정책과 alias

프로필(`rig_layer_tool/rig_layers/profiles/generic_biped.json`)이 역할명·접미사·루트 기본값을 담고, 레이어의 `name_policy`가 이를 덮어쓴다. 최소한 다음을 포함한다.

- 역할 alias: `toe ↔ theeth` 등 스크립트 간 불일치 목록
- 접미사: `_drv_jnt`, `_FK_jnt`, `_IK_jnt`, `_rev_jnt`, `_ctl`, `_placement`, `_offset`
- 제외 패턴: twist/roll, 리프 조인트 등

프로필은 편집 가능한 데이터이며 캡처 기본값이 아니다. 양발 보행 가정을 다시 넣는 것이므로, 다른 형태의 리그는 프로필을 교체하거나 레이어의 `name_policy`로 덮어쓴다.

### 3.7 기존 포맷 어댑터 (읽기 전용)

| 원본 포맷 | 처리 |
|---|---|
| `maya_skeleton_constraints` v1 (`constraint/constraint_json.py`) | 읽기 전용 import → `constraint`/`controller` 행으로 변환. `source.format`에 원본 기록 |
| `maya_three_group_constraints` (`constraint/group2_three_group_import_partial.json`) | 읽기 전용 import. `reference.mapping`이 "not behaviorally verified"이므로 변환 행은 기본 미선택 + 경고 |

두 포맷은 서로 다르며(`docs/01-plan/features/rig-group-constraints.plan.md`의 기존 판단 유지), 새 스키마와도 섞지 않는다. 어댑터는 **읽기만** 하고 원본 파일을 쓰지 않는다.

## 4. 모듈 구조

```
rig_layer_tool/rig_layers/
  __init__.py              # __version__, show(), install_shelf()
  core/
    __init__.py
    schema.py              # 행/레이어 dataclass, JSON 직렬화·검증, format/version 검사
    identity.py            # ref 해석, alias, 모호 판정
    capture.py             # 씬 → 행 (kind별 캡처, 탭 열 때 지연 스캔)
    apply.py               # 행 → 씬, 의존성 순서, 단일 undo 청크, 롤백
    diff.py                # 구조/포즈 diff (월드 매트릭스, 어트리뷰트)
    store.py               # 레이어 파일 + 매니페스트, 원자적 쓰기, UTF-8
    adapters/
      constraint_json_v1.py
      three_group.py
  ui/
    __init__.py
    dialog.py              # 메인 다이얼로그 (탭, 레이어 트리, 행 테이블, staged 목록)
    layer_tree.py          # 체크박스 레이어 트리 모델
    row_table.py           # Use/Kind/Name/Status 행 테이블
    pose_report.py         # pose 델타 표시
  shelf/
    __init__.py
    install_shelf.py       # sys.path 보정 + 셸프 버튼 추가/제거
  profiles/
    generic_biped.json
```

규칙: `core`는 `maya.cmds`와 `maya.api.OpenMaya`만 사용하고 UI를 모른다. `ui`는 `core`만 호출한다. `adapters`는 기존 스크립트를 **import하지 않고** JSON만 읽는다.

## 5. UI 구조

메인 다이얼로그 하나, 탭 4개. 각 탭은 같은 스키마의 서로 다른 레이어 집합을 보여준다.

| 탭 | 포함 kind | 스코프 |
|---|---|---|
| 1 Joint | `joint`, `transform` | envelop / skeleton / system (하위 레이어로 분리) |
| 2 Joint + Controller | + `controller` | skeleton / system / controls. 컨트롤러만 레이어로도 가능 |
| 3 + Constraint·IK·Locator | + `constraint`, `ik_handle`, `locator`, `connection` | 전체 |
| 4 + Driven key·보조 메시 | + `driven_key`, `mesh` | 전체 |

레이아웃:

- 좌측: 레이어 트리. 열 = Use(삼상태 체크) / Layer / Scope / Rows / Requires / Status.
- 우측: 선택 레이어의 행 테이블. 열 = Use / Kind / Name / Type / Parent·Target / Status / Reason.
- 하단: staged 요약(선택 행 수, 삭제 대기 행 수, 예상 변경), 버튼 = Register selection, Import layer…, Export checked…, Preview, Apply, Revert staged.
- 보조 패널: pose 리포트(노드별 월드 매트릭스 before/after, 최대 성분 델타, 기여 행).

조작 의미:

- 체크 해제 또는 Delete = **대기 목록에서만 제거**. 씬은 변하지 않는다.
- Apply = 선택된 유효 행만, 의존성 순서로, undo 청크 하나로 적용.
- import 시 기존 노드 삭제는 별도 명시 모드(파괴적, 미리보기 필수).
- Preview는 씬을 변경하지 않는다.

## 6. 셸프 구조

`rig_layer_tool/rig_layers/shelf/install_shelf.py`:

1. 패키지 부모 폴더(`rig_layer_tool/`)를 `sys.path`에 없으면 추가한다(멱등).
2. 셸프 탭(예: `MCA Rig`)을 얻거나 만들고 `cmds.shelfButton`을 추가한다. `sourceType='python'`, `annotation`, `image` 또는 라벨을 지정한다.
3. 버튼 명령은 **자기 완결**이어야 한다. 세션이 바뀌면 `sys.path`가 초기화될 수 있으므로 명령 안에서 경로 보정 후 import한다.

```python
# 버튼에 기록되는 명령 (개념)
import sys; p = r'C:/Users/<your-user>/Documents/mca_preferences/MCAEditor/scripts/rig_layer_tool'
if p not in sys.path: sys.path.insert(0, p)
from rig_layers.ui import dialog; dialog.show()
```

`install()` / `uninstall()` 함수를 노출한다. `userSetup.py`는 필요 없도록 설계한다(이 폴더에 존재하지 않음).

## 7. 캡처·적용 흐름과 롤백 정책

**Export**: 루트 선택(선택 또는 프로필) → 탭을 열 때 해당 스코프만 스캔 → 행 생성 → 체크된 행만 레이어 파일에 기록 → 매니페스트 갱신. 씬을 변경하지 않는다. 기록할 폴더는 Export 버튼을 누를 때 고른다. 고른 폴더는 그 export 에만 쓰고 Journal & backup folder 필드는 바꾸지 않는다.

**Import**: 레이어 파일 로드 → 전체 행 해석 → 상태 표 → 사용자 선택 → Preview(구조 diff + pose 델타) → Apply.

**롤백 정책(선택)**: 스크립트 2 방식 — `undoInfo(openChunk, chunkName='Apply rig layers')` 후 예외 시 `closeChunk` + `cmds.undo()` + 재발생. 스크립트 1처럼 부분 생성 상태를 남기지 않는다. 근거: 스크립트 2가 이미 검증 가능한 완전 롤백을 쓰고 있고, 레이어 적용은 실패 시 중간 상태가 더 위험하다.

**적용 후 검증**: `_verify_constraint_binding` 방식의 대상/축 확인, IK 핸들의 시작·끝 조인트 확인, 드리븐 키 커브 수 확인, pose 델타 재측정. 실패 행은 리포트에 남긴다.

## 8. 기존 스크립트·포맷과의 관계

- 두 빌드 스크립트와 `constraint_json.py`는 **수정하지 않는다**.
- 새 툴은 이들을 import하지 않는다. 필요하면 JSON만 읽는다.
- 수정 없음 확인(세션 중 `Get-Item`): `build_fk_ik_reverse_from_skeleton.py` 18810 bytes / 2026-12-04 22:04:29, `build_controls_from_scene_reference.py` 104043 bytes / 22:07:21, `constraint_json.py` 26559 bytes / 13:14:02. 모두 이번 세션 작업 시작(23:49) 이전 시각이다.
- 기존 `maya_skeleton_constraints`, `maya_three_group_constraints`, `maya_rig_constraint_plan` 포맷은 각각 별도 어댑터로만 다룬다.

## 9. 미확인 사항

- `rig_layer_tool/`가 Maya `sys.path`에 포함되는지 확인되지 않았다. 이 셸 환경에 `MAYA_*` 환경 변수가 없고 폴더에 `userSetup.py`도 없다. → 설치 스크립트가 경로를 직접 넣는다.
- 참고할 기존 셸프 설치 스크립트가 없다. `.gitignore`는 `controller/install_curve_recreator_shelf.py`를 가리키지만 실제 파일은 없다.
- 보조 메시 지오메트리 포함 여부는 기본 제외로 설계했다. 포함이 필요하면 별도 결정.
- Maya 2027에서의 실제 왕복 검증(제약·IK·드리븐 키 복원)은 구현 후 승인 범위에서만 수행한다.

## 10. 완료 기준 (구현 단계에서 확인)

- 기존 스크립트 3종의 파일 해시가 변하지 않는다.
- 레이어 파일 왕복 후 체크된 행만 적용되고, 체크 해제·삭제된 행은 씬에 영향이 없다.
- Apply 1회 = undo 1회, 실패 시 완전 롤백.
- `values` 미선택 import에서 `values`로 인한 pose 델타가 0으로 보고되고, 제약·IK·드리븐 키로 인한 델타는 별도로 표시된다.
- 모호·누락·잠금·의존성 누락 행이 자동 적용되지 않고 사유와 함께 표시된다.
- 셸프 버튼만으로 새 세션에서 다이얼로그가 열린다.

## 11. 구현 결과 (2026-12-05)

설계와 달리 확정된 부분:

- **삭제 기능은 만들지 않았다.** 노드 삭제는 복구가 가장 어렵다. 행 제외는 대기 목록에서만 빠지고 씬은 그대로 둔다. 실제 삭제가 필요하면 Maya에서 수동으로 하고 저널로 되돌릴 수 있다.
- **실패 정책 기본값은 `skip`.** 적용 중 예외가 나면 그 행만 `blocked`로 보고하고 건너뛰며, 나머지 행은 그대로 적용된다. 실제 520행 적용에서 예외 하나가 세 번 전체를 되돌린 뒤에 바뀌었다. `on_error='rollback'`으로 트랜잭션 전체 `undo`를 다시 켤 수 있다.
- **루트 밖 부모는 boundary로 처리한다.** 캡처한 루트보다 위에 있는 부모는 캡처하지도 생성하지도 않으며, 이미 존재해야 한다.
- **잠금은 캡처만 하고 적용하지 않는다.** 잠긴 대상은 `blocked`로 보고하고 임의로 해제하지 않는다.
- **저널은 변경을 디스크에 먼저 기록한다.** 크래시, 파일 리로드, undo 스택 소멸 뒤에도 `Revert`가 동작한다. 이미 되돌린 저널은 다시 되돌릴 수 없고, 씬이 저널과 다르면 강제 확인을 받는다.
- **제약·IK·드리븐 키는 생성 노드로 저널에 남긴다.** 되돌리기는 노드 삭제로 끝난다.

구현 위치: `rig_layer_tool/rig_layers/`(core, kinds, adapters, ui, shelf, profiles), 검증 `rig_layer_tool/validation/test_rig_layers_offline.py`.

검증 범위: 오프라인 33개 테스트 통과(`rig_layer_tool/validation/results/rig_layers_offline.json`). 가짜 씬 기준이며 **Maya 실기 검증은 하지 않았다.**
