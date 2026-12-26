import { Linking, Platform, StyleSheet, Text, View } from 'react-native';

import { parseInline, parseMarkdownBlocks, type MdInline } from '../lib/markdown';
import { useAppTheme } from '../theme/theme-provider';

export const monoFont = Platform.select({
  ios: 'Menlo',
  android: 'monospace',
  default: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
});

function safeUrl(href: string): string | null {
  return /^(https?:|mailto:)/i.test(href) ? href : null;
}

function Inline({ text, color, size }: { text: string; color: string; size: number }) {
  const t = useAppTheme();
  const pieces = parseInline(text);
  return (
    <>
      {pieces.map((piece: MdInline, index: number) => {
        switch (piece.type) {
          case 'bold':
            return (
              <Text key={index} style={{ fontWeight: '700' }}>
                {piece.text}
              </Text>
            );
          case 'italic':
            return (
              <Text key={index} style={{ fontStyle: 'italic' }}>
                {piece.text}
              </Text>
            );
          case 'code':
            return (
              <Text
                key={index}
                style={{
                  fontFamily: monoFont,
                  fontSize: size - 1,
                  backgroundColor: t.colors.codeBg,
                  color: t.colors.text,
                }}
              >
                {piece.text}
              </Text>
            );
          case 'link': {
            const url = safeUrl(piece.href);
            return (
              <Text
                key={index}
                accessibilityRole="link"
                onPress={url ? () => void Linking.openURL(url) : undefined}
                style={{ color: url ? t.colors.info : color, textDecorationLine: url ? 'underline' : 'none' }}
              >
                {piece.text}
              </Text>
            );
          }
          default:
            return <Text key={index}>{piece.text}</Text>;
        }
      })}
    </>
  );
}

export function MarkdownView({ text }: { text: string }) {
  const t = useAppTheme();
  const blocks = parseMarkdownBlocks(text);
  const bodySize = t.fontSize.base;
  const bodyColor = t.colors.text;

  return (
    <View style={{ gap: t.spacing.sm }}>
      {blocks.map((block, index) => {
        switch (block.type) {
          case 'heading': {
            const size = block.level === 1 ? t.fontSize.lg : block.level === 2 ? t.fontSize.md : t.fontSize.base;
            return (
              <Text
                key={index}
                selectable
                accessibilityRole="header"
                style={{ color: t.colors.textStrong, fontSize: size, lineHeight: size + 6, fontWeight: '700', marginTop: t.spacing.xs }}
              >
                <Inline text={block.text} color={t.colors.textStrong} size={size} />
              </Text>
            );
          }
          case 'code':
            return (
              <View
                key={index}
                style={{
                  backgroundColor: t.colors.codeBg,
                  borderColor: t.colors.borderSoft,
                  borderWidth: StyleSheet.hairlineWidth,
                  borderRadius: t.radius.md,
                  padding: t.spacing.md,
                }}
              >
                {block.lang ? (
                  <Text style={{ color: t.colors.muted, fontSize: t.fontSize.xs, fontFamily: monoFont, marginBottom: t.spacing.xs }}>
                    {block.lang}
                  </Text>
                ) : null}
                <Text selectable style={{ color: t.colors.textSoft, fontFamily: monoFont, fontSize: t.fontSize.sm, lineHeight: t.lineHeight.sm + 2 }}>
                  {block.code}
                </Text>
              </View>
            );
          case 'list':
            return (
              <View key={index} style={{ gap: t.spacing.xs }}>
                {block.items.map((item, itemIndex) => (
                  <View key={itemIndex} style={{ flexDirection: 'row', gap: t.spacing.sm }}>
                    <Text style={{ color: t.colors.muted, fontSize: bodySize, lineHeight: t.lineHeight.base, minWidth: 16 }}>
                      {block.ordered ? `${itemIndex + 1}.` : '•'}
                    </Text>
                    <Text selectable style={{ flex: 1, color: bodyColor, fontSize: bodySize, lineHeight: t.lineHeight.base }}>
                      <Inline text={item} color={bodyColor} size={bodySize} />
                    </Text>
                  </View>
                ))}
              </View>
            );
          case 'quote':
            return (
              <View key={index} style={{ borderLeftWidth: 2, borderLeftColor: t.colors.borderStrong, paddingLeft: t.spacing.md }}>
                <Text selectable style={{ color: t.colors.muted, fontSize: bodySize, lineHeight: t.lineHeight.base }}>
                  <Inline text={block.text} color={t.colors.muted} size={bodySize} />
                </Text>
              </View>
            );
          case 'divider':
            return <View key={index} style={{ height: StyleSheet.hairlineWidth, backgroundColor: t.colors.border }} />;
          default:
            return (
              <Text key={index} selectable style={{ color: bodyColor, fontSize: bodySize, lineHeight: t.lineHeight.base }}>
                <Inline text={block.text} color={bodyColor} size={bodySize} />
              </Text>
            );
        }
      })}
    </View>
  );
}
