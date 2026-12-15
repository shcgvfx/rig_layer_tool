# rig_layer_tool

[English](README.md) | **한국어**

Maya 2027 레이어 JSON 툴. 조인트, 컨트롤러, 제약, IK 핸들, 로케이터, 드리븐 키, 보조 메시를
레이어 단위로 export/import 하고, 적용을 되돌릴 수 있다.

## 사용 조건과 제한

첫 export 전에 읽어 주세요. 이 툴은 구조와 포즈를 복원하는 것이지 씬 전체를 복원하지 않습니다.

### 사용 조건

- **Maya 2027.** 실행 파일은 Maya 2027 만 자동 탐지합니다. 다른 버전은 `MAYA_EXE` 을 직접 지정합니다.
- **다이얼로그에는 PySide6** 가 필요합니다. Maya 2027 에 함께 들어 있습니다. 오프라인 테스트는 표준 라이브러리만 있으면 됩니다.
- **`rig_layer_tool.bat` 은 Windows 전용입니다.** `rig_layers` 패키지 자체는 Maya 와 PySide6 외에는 필요 없습니다.
- **툴을 옮기면 셸프 버튼을 다시 설치해야 합니다.** 버튼 명령에 이 컴퓨터의 폴더 경로가 들어가므로, 다른 컴퓨터에서 쓰거나 폴더를 옮긴 뒤에는 `install_shelf.install()` 을 다시 실행합니다.

### 캡처하지 않거나 복원하지 않는 것

| 영역 | 제한 |
|---|---|
| 값 | 노드 행에는 `translate`, `rotate`, `scale`, `jointOrient` 만 저장합니다. `visibility`, `rotateOrder`, `segmentScaleCompensate`, `inheritsTransform`, 트랜스폼 Limit 값은 같은 루트의 `channels` 레이어에 실립니다. |
| 잠금 | `channels` 레이어가 기록한 플러그를 잠그고, 잠그기만 합니다. 씬이 이미 잠근 플러그는 잠긴 채로 두고, 레이어가 기록하지 않은 플러그는 풀지 않습니다. Revert 는 그 실행이 건 잠금만 풉니다. 기록 대상은 `translate`, `rotate`, `scale`, `jointOrient`, `visibility` 와 그 XYZ 자식이고, Limit 리프나 커스텀 어트리뷰트의 잠금은 캡처하지 않습니다. 잠금을 풀지 않으므로 두 번째 Apply 는 자기가 잠근 노드 행을 `blocked` 로 보고합니다. |
| 제약 | `parentConstraint`, `pointConstraint`, `orientConstraint`, `scaleConstraint`, `aimConstraint`, `poleVectorConstraint` 만 지원합니다. 다른 타입은 `unsupported` 입니다. |
| 애니메이션 | 드리븐 키만 다룹니다. 시간 기반 키프레임(`animCurveTA`, `animCurveTL`, `animCurveUT` 등)은 캡처하지 않고 해당 kind 도 없습니다. |
| 유틸리티 노드 | 제약 노드, `ikHandle`, `ikEffector`, `skinCluster`, `dagPose`, `objectSet`, `shadingEngine`, `unitConversion`, `timeToUnitConversion`, `time1`, 모든 `animCurve*` 는 유틸리티 행으로 캡처하지 않습니다. 다른 kind 가 소유하거나 Maya 가 다시 만들기 때문입니다. 따라서 바인드 포즈는 저장되지 않습니다. |
| 메시와 스킨 | 캡처하지 않습니다. mesh 행과 skin 행은 이 빌드에서 빠졌습니다. 예전 파일에 들어 있는 mesh/skin 행은 import 때 보고하고 버리며, 나머지 행은 그대로 읽습니다. |
| 디포머 | 캡처하지 않습니다. |
| 레퍼런스 | Maya 레퍼런스는 처리하지 않습니다. |
| 메시 노멀 | 포인트, 폴리곤 연결, UV 세트, 하드/소프트 엣지, 셰이딩, 디스플레이는 캡처하고 복원합니다. 저장된 노멀은 다시 쓰지 않고 잠그지도 않습니다. 이 빌드에서 `lockVertexNormals` 가 노멀을 전부 다시 계산하고 `setFaceVertexNormal` 은 크래시를 일으키기 때문입니다. 셰이프 79개 복원 실측에서 최대 노멀 차이는 1.1e-06 이었고, 노멀 잠금 상태는 77개에서 달랐습니다. |
| 커스텀 어트리뷰트 | 부모가 있거나 multi(복합·배열)인 어트리뷰트는 `unsupported` 로 캡처됩니다. 이름이나 타입이 없는 어트리뷰트, 값 목록이 없는 enum 도 마찬가지입니다. 그런 행은 `unsupported` 로 보고하고 건너뜁니다. |
| 삭제 | 노드 삭제 기능은 없습니다. |

### Apply 가 하지 않는 일

- 잠겼거나 이미 구동 중인 대상을 덮어쓰지 않습니다. 그 행을 보고하고 건너뜁니다.
- 사용자가 모르게 플러그 잠금을 풀지 않습니다. 푸는 곳은 Revert 하나뿐이고, 그 실행이 건 잠금만 풉니다.
- Export, Import, Preview, `Show plan` 은 씬을 바꾸지 않습니다. 씬을 바꾸는 것은 Apply, `Apply next step`, `Revert...` 뿐입니다.

## 구조

```
rig_layer_tool/
  README.md              영어 문서 (기본)
  README.ko.md           이 문서
  run.py                 진입점 (Maya Script Editor, 명령줄)
  rig_layer_tool.bat     더블클릭 실행 파일
  launch.mel             .bat 이 Maya 에 넘기는 시작 스크립트
  rig_layers/            패키지 (core, kinds, adapters, ui, shelf, profiles)
  validation/            오프라인 검증과 결과
  docs/                  설계 문서
```

## 설치 (Maya Python 탭에서 실행)

```python
import sys
sys.path.insert(0, r'<rig_layer_tool folder>')
from rig_layers.shelf import install_shelf
install_shelf.install()          # safe_rig_tools 셸프에 RigLayers 버튼 추가
```

`<rig_layer_tool folder>` 는 `run.py` 가 들어 있는 폴더다. 이 툴이 사용하고 있는 스크립트 폴더이며, 보통 Maya preferences 를 담고 있는 폴더(`.../<Maya preferences>/scripts/rig_layer_tool` 같은 곳) 안에 있다. 그 구조를 그대로 쓸 필요는 없고, `sys.path` 가 그 폴더를 가리키기만 하면 다른 폴더여도 된다.
버튼 명령은 sys.path 를 스스로 보정하므로 새 세션에서도 동작한다.
`install()` 은 `safe_rig_tools` 탭을 선택 상태로 만들고 결과를 한 줄 출력한다.
이전 버전의 탭이 남아 있다면 `install_shelf.remove_shelf(<이전 탭 이름>)` 로 지운다.
버튼이 어디 있는지 확인하려면 `install_shelf.status()` 를 쓴다.
같은 세션에서 모듈을 이미 불러왔다면 `importlib.reload(install_shelf)` 로 갱신한다.
다이얼로그를 바로 열려면:

```python
from rig_layers.ui import dialog
dialog.show()
```

## 실행 파일

| 파일 | 용도 | 검증 |
|---|---|---|
| `run.py` | 진입점. Maya Script Editor 와 명령줄 양쪽에서 쓴다 | 전 분기 실행 확인 |
| `rig_layer_tool.bat` | Maya 2027 실행 + 다이얼로그 열기. `test` / `help` 인자 | help·test·unknown·launch 인자 전달 확인 |
| `launch.mel` | `.bat` 이 Maya 에 넘기는 시작 스크립트 | 안의 Python 문자열 컴파일만 확인 |

### run.py

Maya 에서는 import 형태를 권장한다. `__file__` 이 살아 있어 폴더를 스스로 찾는다.

```python
import sys
sys.path.insert(0, r'<rig_layer_tool folder>')
import run
run.run('install')     # 셸프 버튼 추가
run.run('show')        # 다이얼로그 열기
```

`exec` 형태도 동작한다. 다만 `__file__` 이 없어 폴더를 `RIG_LAYER_TOOL_DIR` 또는 `sys.path` 에서
찾는다. 그래서 `sys.path` 를 먼저 넣어 주거나 환경변수를 설정해야 하고, 실행 즉시 다이얼로그가 열린다.

```python
import sys
p = r'<rig_layer_tool folder>'
sys.path.insert(0, p)
exec(open(p + '/run.py').read())
```

명령줄:

```
python rig_layer_tool/run.py selftest
python rig_layer_tool/run.py help
```

`tool_dir()` 은 `rig_layers/__init__.py` 에 `__version__` 이 있고 `core/schema.py`, `ui/dialog.py` 가
있는 폴더만 인정한다. 비활성화되었거나 일부만 복사된 폴더를 `sys.path` 에서 실수로 집지 않는다.

### 코드를 고친 뒤 Maya 에서 갱신

`importlib.reload` 는 예전 모듈 객체를 그대로 남겨서, 디스크의 파일이 고쳐져도 이전 코드가 계속 돌 수 있다.
`rig_layers.reload_tool()` 은 `sys.modules` 에서 `rig_layers*` 를 모두 지우고 다시 import 한다.

```python
import sys
p = r'<rig_layer_tool folder>'
if p not in sys.path: sys.path.insert(0, p)
import rig_layers
print(rig_layers.reload_tool())      # rig_layers 1.1.0 from ... 가 찍혀야 한다
from rig_layers.ui import dialog
dialog.show()
```

다이얼로그는 열릴 때와 Apply 를 누를 때마다 `rig_layers <버전> from <폴더>` 를 로그 맨 앞에 찍는다.
이 줄이 없거나 예전 버전이면 갱신이 안 된 것이다.

### rig_layer_tool.bat

```
rig_layer_tool.bat          Maya 2027 실행 + 다이얼로그
rig_layer_tool.bat test     오프라인 검증 (Maya 불필요)
rig_layer_tool.bat help     사용법
```

- Maya 2027 만 자동 탐지한다. 다른 버전은 `MAYA_EXE` 을 직접 지정한다.
- `MAYA_EXE` 은 `maya.exe` 같은 실행 파일이어야 한다. `.bat` 을 지정하면 `start` 가
  `cmd /K` 로 감싸면서 따옴표가 깨져 스크립트가 실행되지 않는다.
- 이 파일은 CRLF 로 저장해야 한다. LF 로 저장하면 파일 뒤쪽의 `goto` 라벨을 찾지 못한다.

## 사용

1. 아웃라이너에서 노드를 고르고 `Register selection` 을 누른다. 선택한 노드가 어떤 루트에도 들지 않으면 루트 키를 자동으로 만들어 넣고, 종류별 레이어를 채운다. 레이어는 탭마다 하나씩이고 누적되지 않는다: 1 Joint(`joint`, `transform`), 2 Joint + Controller(`controller`), 3 Locator(`locator`), 4 IK Handler(`ik_handle`), 5 Constraint(`constraint`), 6 Driven Key(`driven_key`). 루트마다 보조 레이어 세 개(`S6_<root>_connections`, `S6_<root>_utility`, `S6_<root>_channels`)가 마지막 탭에 더 붙는다. 연결과 유틸리티 노드, 그리고 트랜스폼 Limit·잠금·visibility·rotateOrder·트랜스폼 스위치만 담는다. 제약 레이어(탭 5)는 같은 루트의 IK 레이어(탭 4)에 IK 핸들이 들어 있으면 그 레이어를 `requires` 로 갖는다. 그래서 제약이 구동하는 핸들보다 뒤에 적용된다. mesh 와 skin 은 캡처하지 않는다.
   `Register selection with its children` 을 끄면 고른 노드만 들어가고, 켜 두면 하위 전체가 들어간다.
2. 루트 키(skeleton, system, controls, envelop)를 직접 넣거나 프로필을 불러온 뒤, export 해 둔 JSON 레이어를 다시 불러올 수 있다.
   `Import layers...` 는 파일 대화상자에서 여러 JSON 을 한 번에 고를 수 있다. 고른 순서대로 읽고, 읽지 못한 파일만 보고하고 건너뛴다. 레이어 파일이 가진 루트 매핑(`roots`)을, 구버전 파일이면 같은 폴더의 `manifest.json` 에서 가져와 루트 표에 없는 키만 넣는다. 파일만 다른 폴더로 옮기면 루트 정보를 잃으므로 `manifest.json` 과 함께 옮긴다.
3. 레이어와 행을 체크박스로 고른다. `Delete` 키는 행을 대기 목록에서만 뺀다(씬 변화 없음).
4. `Preview` 로 상태와 사유를 확인한다.
5. `Apply` 로 적용한다. 적용 1회 = undo 1회.

`Export checked` / `Export all` / `Export layer` 는 누를 때 폴더를 고른다. 고른 폴더는 그 export 에만 쓰고, `Journal & backup folder` 필드(Apply 저널과 씬 백업 위치)는 바꾸지 않는다. 취소하면 아무것도 쓰지 않고, 선택 창은 마지막 export 폴더에서 시작한다. `Export checked` 는 트리에서 체크한 레이어와 `Use` 가 켜진 행만 쓰고, `Export all` 은 체크와 무관하게 전부, `Export layer` 는 현재 탭에서 고른 레이어 하나만 쓴다.

`Create missing boundary parents` 가 켜져 있으면, 루트 밖에 있는 경계 그룹이 씬에 없을 때 Apply 가 빈 transform 으로 만들고 저널에 남긴다. `Revert...` 로 함께 사라진다.

`Create missing parent groups` 는 루트 안쪽의 부모 그룹까지 같은 방식으로 만든다. 어떤 행도 만들지 않는 부모 그룹(부분 레이어만 import 했을 때 흔하다)이 없으면 그 아래 행이 전부 막히기 때문이다. 이미 있는 그룹은 건드리지 않는다.

노드가 이미 있으면 값을 갱신하고, 없으면 새로 만든다. 정확한 상대 경로가 없을 때는 같은 루트 안에서 리프 이름으로 노드를 찾아 쓰는데, 그 노드가 예상 부모 아래에 없으면 다른 노드로 보고 재사용하지 않고 정확한 경로에 새로 만든다. 같은 이름이 두 깊이에 있는 리그에서 엉뚱한 노드를 옮기는 사고를 막기 때문이다. 그래도 재부모화 대상이 자기 자식이면 그 행은 `blocked` 로 보고하고 건너뛴다(트랜잭션 전체를 되돌리지 않는다).

적용 순서는 레이어 단위가 아니라 행 단위로 정렬한다. 부모와 참조 대상이 먼저 만들어지므로, 서로를 참조하는 레이어(컨트롤러와 그 아래 조인트)도 한 번에 적용된다. `channels` 행은 항상 맨 뒤에 온다. 플러그를 잠그므로 아직 값을 써야 하는 행보다 먼저 오면 안 된다.

`Pose` 체크가 켜진 행만 TRS 와 jointOrient 값을 적용한다. 꺼 두면 구조만 적용되고 포즈는 그대로다.

## 제약 해제와 복구

체크한 제약 행의 구동을 멈추는 버튼은 둘이고, 어느 쪽도 노드를 지우지 않는다.

- `Release (zero)` 는 각 제약의 타깃 가중치를 전부 0 으로 쓴다. 제약 노드와 출력 연결은 그대로 남는다.
- `Release (disconnect)` 는 제약 출력을 구동 대상 노드에서 떼어 낸다. 가중치는 그대로다.

조인트와 컨트롤러를 움직인 뒤 `Restore constraints` 를 누르면 같은 노드가 그대로 돌아온다. 저널 헤더에 방식이 기록되므로 버튼 하나로 두 방식을 모두 되돌린다.

- 체크한 레이어의 `constraint` kind 행 중 `Use` 가 켜진 행만 건드린다. 그래서 제약 하나만 따로 해제할 수 있다.
- `ref` 가 이 씬의 제약 노드로 해석되지 않는 행은 추측하지 않고 보고만 한다.
- 다른 노드가 구동하는 가중치는 쓸 수 없으므로, `Release (zero)` 가 그 구동 연결을 먼저 끊고 `Restore constraints` 가 값을 되돌린 뒤 다시 잇는다.
- 타깃도 출력도 없는 제약은 해제할 것이 없으므로 보고하고 건너뛴다.
- 이미 해제된 제약은 그대로 두고 "already released" 로 보고한다. 그래서 두 번째로 눌러도 저널을 하나 더 쓰지 않는다.
- pole vector 제약은 `constraint` 행이 아니라 IK 핸들 행에 속하므로 여기서는 해제되지 않는다.
- 해제도 적용처럼 저널에 남으므로, 크래시나 파일 리로드 뒤에도 `Restore constraints` 가 동작한다.
- `Restore constraints` 는 되돌리지 않은 해제 중 가장 최근 하나만 되돌린다. 한 번 더 누르면 그 앞의 해제로 넘어간다. `Apply next step` 의 단계 기록은 건드리지 않는다.
- 모든 op 는 씬을 바꾸기 전에 기록된다. 그 뒤 쓰기가 실패하면 씬에 없는 op 가 저널에 남으므로, `Restore constraints` 가 불일치를 보고하고 강제 여부를 묻는다.

## 복구

- 적용 전에 변경 내용을 저널(JSONL)에 먼저 기록한다. `Revert...` 는 그 저널을 역순으로 되돌린다.
- 크래시, 파일 리로드, undo 스택 소멸 뒤에도 동작한다.
- 이미 되돌린 저널은 다시 되돌릴 수 없다. 씬이 저널과 다르면 강제 확인을 받는다.
- 적용 중 예외가 나면 그 행만 `blocked` 로 보고하고 건너뛴다. 나머지 행은 그대로 적용된다.
  `Skip rows that fail instead of rolling back` 을 끄면(`on_error='rollback'`) 트랜잭션 전체를 rollback 한다.
- `Save a scene copy before Apply` 를 켜면 적용 전에 씬 사본을 쓴다(Maya 쓰기 권한 필요).
- 노드 삭제 기능은 없다. 복구가 가장 어렵기 때문에 의도적으로 뺐다.

## 검증

```
python rig_layer_tool/validation/test_rig_layers_offline.py
python rig_layer_tool/run.py selftest
rig_layer_tool.bat test
python rig_layer_tool/validation/analyze_layer_order.py <레이어 폴더>
```

오프라인 183개 테스트(`test_rig_layers_offline.py` 149개, `test_rig_layers_dependencies.py` 34개)가 가짜 씬으로 캡처, 적용, 저널, 되돌리기를 검증한다.
`analyze_layer_order.py` 는 내보낸 레이어 폴더를 읽기 전용으로 검사해, import 때 복원할 루트와 행 순서, 레이어 간 참조를 보고한다.
`probe_ik_in_ma.py` 는 ASCII `.ma` 를 읽기 전용으로 파싱해 IK 핸들마다 시작 조인트, 끝 이펙터, 그 이펙터의 부모를 출력한다.
`probe_ma_lines.py` 는 `.ma` 에서 특정 이름이 들어간 원본 줄을 보여준다.
결과는 `validation/results/rig_layers_offline.json` 에 기록된다.

`test_rig_layers_dialog.py` 는 PySide6 가 필요하므로 `run.py selftest` 에 포함되지 않는다. Maya 2027 의 Python(Maya `bin` 폴더의 `mayapy.exe`)으로 실행하고, 다이얼로그를 오프스크린으로 합성 레이어에 대해 띄우므로 씬이 필요 없다:

```
mayapy.exe rig_layer_tool/validation/test_rig_layers_dialog.py
```

버튼 구성, 트리와 행의 열, export 폴더 선택(취소한 경우와 `Journal & backup folder` 필드가 그대로 남는 경우 포함), 계획 텍스트, Apply 진입 조건, import 루트 처리, 그리고 가짜 씬에 대한 제약 해제·복구까지 60개를 검증한다. 결과는 `validation/results/rig_layers_dialog.json` 에 기록된다.

### 끝 조인트가 시작 조인트와 같은 IK 핸들

리그는 시작 조인트와 끝 조인트가 같은 핸들(끝 이펙터가 시작 조인트의 자식)을 가질 수 있다.
Maya 는 이때 `endEffector` 에 조인트를 넘기면 `<시작 조인트> is not an ancestor of effector<n>` 로 실패하고,
그 예외 하나가 실행 전체를 rollback 시켰다. 적용은 끝 조인트 아래에 `ikEffector` 를 먼저 만들고 그 노드를
`endEffector` 로 넘긴다. 만들어진 이펙터는 저널에 기록되어 Revert 가 함께 지운다.
끝 조인트가 시작 조인트 아래에 없으면 예외 대신 `blocked` 로 보고하고 그 행만 건너뛴다.

실행 파일은 오프라인 경로까지 검증했다.

- `run.py`: `help` 0, `selftest` 0(183 통과), `show`/`install`/`uninstall`/인자 없음 2(Maya 필요 안내),
  모르는 명령 2. 폴더 탐색은 `__file__`, `RIG_LAYER_TOOL_DIR`, `sys.path` 순서로 확인했다.
- `rig_layer_tool.bat`: `help` 0, `test` 0, 모르는 인자 2. 실패하는 python 을 주면 그 종료 코드를
  그대로 돌려준다(7 확인). launch 분기는 `MAYA_EXE` 을 스텁으로 바꿔 `start` 가
  `-script "<tool>\launch.mel"` 을 정확히 넘기는 것까지 확인했다.

**`install_shelf.install()`, `run.py show` / `install` / `uninstall`, `reload_tool()`, `.bat` → `launch.mel` 시작 경로는 오프라인 또는 스텁 `MAYA_EXE` 로만 확인했다.** 캡처·적용·되돌리기 경로는 실제 Maya 에서 실행했다.
`validation/maya_roundtrip/tab_apply.py` 가 리그의 3그룹을 지우고 탭 단위로 레이어를 적용한다. 이제 `channels` 와
`constraints` 레이어도 포함한다. 레이어 파일 15개, 1118행(탭별 337 / 76 / 261 / 444), 건너뜀 0, 누락·초과 노드 0,
타입 불일치 0, 최대 매트릭스 차이 2.2e-09, 구동 플러그 1791개 중 끊김 0, 스킨 웨이트 변화 없음, 드리븐 키 2/2,
제약 85/85 복원, 숨겨진 노드 25개 그대로. 제약 레이어는 모두 자기 루트의 IK 핸들을 담은 탭 3 레이어보다 뒤에 적용됐다.
라이브 실행에서 메시 셰이프 79개를 복원했고 누락·초과 셰이프 0, 포인트·UV 차이 0, 최대 노멀 차이 1.1e-06,
노멀 잠금 상태가 다른 셰이프 77개였다.

**`channels` 레이어는 이제 오프라인만이 아니다.** 위 왕복 검증이 `channels` 레이어(channels 행 427개)를 포함한 실제 리그를
캡처·적용·비교했다. `validation/maya_roundtrip/release_restore.py` 는 같은 리그에서 두 해제 방식과
`Restore constraints` 를 실제 다이얼로그 메서드로 실행한다(Qt 부분만 대체). 제약 레이어 3개의 제약 행 81개가 하나도
빠짐없이 해석됐고, 그중 5개는 해제할 것이 없어 보고만 됐다. `Release (zero)` 는 가중치를 전부 0 으로 쓰고
16개 제약에 걸린 구동 가중치 28개를 모두 끊었고 출력 연결은 그대로 두었다. `Release (disconnect)` 는 출력 378개를
떼어 내고 가중치는 그대로 두었다. 두 방식 모두 확인용 제약의 목적지는 해제 중에는 타깃을 따라가지 않다가 복구 후 다시
따라갔고, 가중치와 연결은 전부 그대로 돌아왔고, 복구 후 최대 매트릭스 차이는 0.0 이었고, 노드는 전부 남았고, 해제 저널에는
reverted 표시가 남았다. 이 실행에서는 행 테이블과 `refresh()` 를 대체했고 모든 행이 체크된 상태였다. 그래서 `Use` 필터와
Qt 버튼 배선은 다이얼로그 테스트가 맡는다. 이 리그의 pole vector 제약 4개는 IK 핸들 행에 속하므로 이 실행이 다루지 않는다.
