export const isNasProjectInventoryRequest = (prompt) =>
  typeof prompt === 'string'
  && /(?:有哪些|列出|清点|盘点|枚举).{0,16}(?:nas.{0,8})?(?:项目|目录|文件夹)|(?:nas.{0,8})?(?:项目|目录|文件夹).{0,16}(?:有哪些|清单|数量)/i.test(prompt)

export const nasProjectDirectoryNames = (entries) =>
  [...new Set(entries.filter((entry) => entry.isDirectory()).map((entry) => entry.name))].sort()

export const renderNasProjectInventoryPrompt = (prompt, directoryNames) => {
  const names = [...new Set(directoryNames.filter((name) => typeof name === 'string'))].sort()
  return [
    'NAS 项目清点的权威数据如下。仅将清单中的每一项视为一个一级项目目录；不要把文件、压缩包或子目录计为项目，不要添加、合并或重复项目。请按清单逐项回答，并说明总数。',
    `一级目录清单（${names.length} 项）：${JSON.stringify(names)}`,
    '',
    '用户请求：',
    prompt,
  ].join('\n')
}
