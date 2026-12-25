import type { Register } from 'claude-code'

// ローカル LLM のタブだけで読み込む(hub.py が CLAUDE_CODE_PLUGIN_DIRS で渡す)。
// 絵や色を変えたいときは、この2つを書き換える。
const CAT = [
  '▟▙     ▟▙ ',
  '█████████ ',
  '██ ███ ██ ',
  '████▄████ ▗▖',
  ' ███████▄▄▞▘',
]
const COLOR = '#4fc3a1'

export const register: Register = on => {
  on('ui.render', { component: 'Welcome' }, ($, e) => {
    const { Box, Text } = $.ui.resolve(e)

    return (
      <Box flexDirection="row" gap={2}>
        <Box flexDirection="column">
          {CAT.map((line, i) => <Text key={String(i)} color={COLOR}>{line}</Text>)}
        </Box>
        <Box flexDirection="column">
          <Text bold color={COLOR}>ローカル LLM</Text>
          <Text>{e.props.model}</Text>
          <Text dimColor>モデルはこのPCで動いています</Text>
          <Text dimColor>{e.props.cwd}</Text>
        </Box>
      </Box>
    )
  })
}
