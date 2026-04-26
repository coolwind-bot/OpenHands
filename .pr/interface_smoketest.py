import asyncio
import shutil
import traceback
from pathlib import Path

from openhands.core.schema.agent import AgentState
from openhands.server.local_workspace_agent_interface import (
    continue_local_workspace_session,
    create_local_workspace_session,
)
from openhands.server.shared import conversation_manager

WORKSPACE = Path('/Users/liujie/Desktop/Project/OpenHands/.pr/interface_case_workspace')
FILE_STORE = Path('/tmp/openhands-interface-store')

PROMPT_1 = (
    'In the current workspace, fix math_utils.py so add(a, b) returns the sum of a and b. '
    'Edit the existing file directly. When you are finished, stop.'
)
PROMPT_2 = (
    'Now create a file named notes.txt in the workspace containing exactly: add fixed\\n '
    'Do not change any other files. When you are finished, stop.'
)


async def wait_for(predicate, timeout=180, interval=3):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(interval)
    return False


async def wait_for_agent_state(conversation_id: str, target_state: AgentState):
    return await wait_for(
        lambda: (
            conversation_manager.get_agent_session(conversation_id) is not None
            and conversation_manager.get_agent_session(conversation_id).get_state()
            == target_state
        ),
        timeout=180,
        interval=2,
    )


async def main():
    if FILE_STORE.exists():
        shutil.rmtree(FILE_STORE)
    FILE_STORE.mkdir(parents=True, exist_ok=True)

    WORKSPACE.mkdir(parents=True, exist_ok=True)
    (WORKSPACE / 'math_utils.py').write_text(
        'def add(a: int, b: int) -> int:\n    return a - b\n',
        encoding='utf-8',
    )
    notes_path = WORKSPACE / 'notes.txt'
    if notes_path.exists():
        notes_path.unlink()

    print({'phase': 'setup_complete', 'workspace': str(WORKSPACE)})

    async with conversation_manager:
        conversation_id = await create_local_workspace_session(PROMPT_1)
        print({'phase': 'create_started', 'conversation_id': conversation_id})

        fixed = await wait_for(
            lambda: 'return a + b'
            in (WORKSPACE / 'math_utils.py').read_text(encoding='utf-8'),
            timeout=180,
            interval=5,
        )
        print(
            {
                'phase': 'create_finished',
                'fixed': fixed,
                'math_utils': (WORKSPACE / 'math_utils.py').read_text(encoding='utf-8'),
            }
        )
        if not fixed:
            raise RuntimeError('math_utils.py was not fixed within timeout')

        finished = await wait_for_agent_state(conversation_id, AgentState.FINISHED)
        print({'phase': 'create_agent_finished', 'finished': finished})
        if not finished:
            raise RuntimeError('agent did not finish the first task within timeout')

        status = await continue_local_workspace_session(conversation_id, PROMPT_2)
        print(
            {
                'phase': 'continue_started',
                'conversation_id': conversation_id,
                'status': str(status),
            }
        )

        note_written = await wait_for(
            lambda: notes_path.exists()
            and notes_path.read_text(encoding='utf-8').strip() == 'add fixed',
            timeout=180,
            interval=5,
        )
        print(
            {
                'phase': 'continue_finished',
                'note_written': note_written,
                'notes': (
                    notes_path.read_text(encoding='utf-8')
                    if notes_path.exists()
                    else None
                ),
            }
        )
        if not note_written:
            raise RuntimeError('notes.txt was not created within timeout')


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except Exception:
        traceback.print_exc()
        raise
