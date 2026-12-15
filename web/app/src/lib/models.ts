/** Display the current model name for DeepSeek's stable API ID. */
export function modelName(serverId: string): string {
  return serverId === 'deepseek-flash' ? 'deepseek-v4.1-flash' : serverId
}
