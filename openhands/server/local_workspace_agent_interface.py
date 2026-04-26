import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, SecretStr

import openhands.agenthub  # noqa: F401
from openhands.core.config.mcp_config import OpenHandsMCPConfigImpl
from openhands.events.action.message import MessageAction
from openhands.events.serialization.event import event_to_dict
from openhands.server.services.conversation_service import (
    create_new_conversation,
    setup_init_conversation_settings,
)
from openhands.server.shared import SettingsStoreImpl, config, conversation_manager
from openhands.storage import get_file_store
from openhands.storage.data_models.conversation_metadata import ConversationTrigger
from openhands.storage.data_models.conversation_status import ConversationStatus
from openhands.storage.data_models.settings import Settings

# Default path of the external YAML configuration file. The file contents control
# the LLM credentials, workspace path, runtime, and other interface settings.
CONFIG_PATH = os.environ.get(
    'OPENHANDS_INTERFACE_CONFIG',
    str(Path.cwd() / '.pr' / 'local_workspace_agent_interface.yaml'),
)

# This wrapper mutates the shared server config before starting or resuming a
# session, so serialize calls to avoid cross-session workspace leakage.
_CONFIG_OVERRIDE_LOCK = asyncio.Lock()


def _disable_default_mcp_injection() -> None:
    setattr(
        cast(Any, OpenHandsMCPConfigImpl),
        'create_default_mcp_server_config',
        staticmethod(lambda host, config, user_id=None: (None, [])),
    )


class InterfaceLLMConfig(BaseModel):
    model: str
    api_key: SecretStr
    base_url: str
    custom_llm_provider: str | None = None

    model_config = ConfigDict(extra='forbid')


class InterfaceAgentConfig(BaseModel):
    runtime: Literal['cli', 'local'] = 'cli'
    workspace_path: str
    file_store_path: str = '/tmp/openhands-interface-store'
    agent: str = 'CodeActAgent'
    max_iterations: int = 20
    confirmation_mode: bool = False
    disable_default_mcp: bool = True

    model_config = ConfigDict(extra='forbid')


class InterfaceConfig(BaseModel):
    llm: InterfaceLLMConfig
    agent: InterfaceAgentConfig

    model_config = ConfigDict(extra='forbid')


def load_interface_config(config_path: str = CONFIG_PATH) -> InterfaceConfig:
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(
            f'Interface config file not found: {path}. '
            'Set OPENHANDS_INTERFACE_CONFIG or create the YAML file first.'
        )

    with path.open('r', encoding='utf-8') as f:
        data: dict[str, Any] = yaml.safe_load(f) or {}
    return InterfaceConfig.model_validate(data)


async def _bootstrap_settings(
    interface_config: InterfaceConfig,
    user_id: str | None,
) -> None:
    settings_store = await SettingsStoreImpl.get_instance(config, user_id)
    settings = Settings(
        agent=interface_config.agent.agent,
        max_iterations=interface_config.agent.max_iterations,
        confirmation_mode=interface_config.agent.confirmation_mode,
        llm_model=interface_config.llm.model,
        llm_api_key=interface_config.llm.api_key,
        llm_base_url=interface_config.llm.base_url,
    )
    await settings_store.store(settings)


@asynccontextmanager
async def _config_override(
    interface_config: InterfaceConfig,
) -> AsyncIterator[None]:
    async with _CONFIG_OVERRIDE_LOCK:
        original_runtime = config.runtime
        original_workspace_base = config.workspace_base
        original_workspace_mount_path = config.workspace_mount_path
        original_workspace_mount_path_in_sandbox = (
            config.workspace_mount_path_in_sandbox
        )
        llm_config = config.get_llm_config()
        original_custom_llm_provider = llm_config.custom_llm_provider
        try:
            runtime = interface_config.agent.runtime
            workspace_path = str(Path(interface_config.agent.workspace_path).resolve())

            config.runtime = runtime
            config.workspace_base = workspace_path
            config.workspace_mount_path = workspace_path
            config.file_store_path = interface_config.agent.file_store_path
            conversation_manager.file_store = get_file_store(
                file_store_type=config.file_store,
                file_store_path=config.file_store_path,
                file_store_web_hook_url=config.file_store_web_hook_url,
                file_store_web_hook_headers=config.file_store_web_hook_headers,
                file_store_web_hook_batch=config.file_store_web_hook_batch,
            )
            llm_config.custom_llm_provider = interface_config.llm.custom_llm_provider
            if interface_config.agent.disable_default_mcp:
                _disable_default_mcp_injection()
            if runtime in ('cli', 'local'):
                config.workspace_mount_path_in_sandbox = workspace_path
            yield
        finally:
            config.runtime = original_runtime
            config.workspace_base = original_workspace_base
            config.workspace_mount_path = original_workspace_mount_path
            config.workspace_mount_path_in_sandbox = (
                original_workspace_mount_path_in_sandbox
            )
            llm_config.custom_llm_provider = original_custom_llm_provider


async def create_local_workspace_session(
    prompt: str,
    user_id: str | None = None,
    config_path: str = CONFIG_PATH,
) -> str:
    """Create a new coding-agent session bound to the YAML-configured workspace.

    The prompt is sent as the initial user message. The returned conversation id
    should be used by `continue_local_workspace_session`.
    """
    interface_config = load_interface_config(config_path)
    async with _config_override(interface_config):
        await _bootstrap_settings(interface_config, user_id)
        agent_loop_info = await create_new_conversation(
            user_id=user_id,
            git_provider_tokens=None,
            custom_secrets=None,
            selected_repository=None,
            selected_branch=None,
            initial_user_msg=prompt,
            image_urls=[],
            replay_json=None,
            conversation_instructions=None,
            conversation_trigger=ConversationTrigger.GUI,
            git_provider=None,
        )
    return agent_loop_info.conversation_id


async def continue_local_workspace_session(
    conversation_id: str,
    prompt: str,
    user_id: str | None = None,
    config_path: str = CONFIG_PATH,
) -> ConversationStatus:
    """Continue an existing coding-agent session bound to the YAML-configured workspace.

    The caller must provide the conversation id returned by
    `create_local_workspace_session`. If the agent loop is no longer running, it
    will be restarted before the new prompt is delivered.
    """
    interface_config = load_interface_config(config_path)
    async with _config_override(interface_config):
        await _bootstrap_settings(interface_config, user_id)
        settings = await setup_init_conversation_settings(
            user_id=user_id,
            conversation_id=conversation_id,
            providers_set=[],
            provider_tokens=None,
        )
        agent_loop_info = await conversation_manager.maybe_start_agent_loop(
            conversation_id,
            settings,
            user_id,
        )
        await conversation_manager.send_event_to_conversation(
            conversation_id,
            event_to_dict(MessageAction(content=prompt)),
        )
    return agent_loop_info.status
