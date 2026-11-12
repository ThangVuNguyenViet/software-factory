import { createBashToolDefinition, createCodemodeExtension, getAgentDir, getShellConfig, truncateTail } from '@earendil-works/pi-coding-agent';
import { Type } from 'typebox';
import { createAoRoleTools } from './role-tools.ts';

// A static import: Pi's extension loader maps it to the host's own package.
// A dynamic import() is not mapped and can resolve a different copy.
export default createAoRoleTools(createCodemodeExtension(), { createBashToolDefinition, getAgentDir, getShellConfig, truncateTail, Type });
