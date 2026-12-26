import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Platform, Pressable, StyleSheet, TextInput, View } from 'react-native';

import { useAppTheme } from '../theme/theme-provider';
import { tapFeedback } from './ui';

export function Composer({
  onSend,
  onStop,
  busy,
  disabled,
  placeholder,
}: {
  onSend: (text: string) => boolean;
  onStop: () => void;
  busy: boolean;
  disabled?: boolean;
  placeholder?: string;
}) {
  const t = useAppTheme();
  const [text, setText] = useState('');
  const [height, setHeight] = useState(44);
  const [focused, setFocused] = useState(false);
  const canSend = text.trim().length > 0 && !busy && !disabled;

  const submit = () => {
    if (!text.trim() || busy || disabled) return;
    if (onSend(text)) {
      setText('');
      setHeight(44);
      tapFeedback('light');
    }
  };

  return (
    <View
      style={{
        flexDirection: 'row',
        alignItems: 'flex-end',
        gap: t.spacing.sm,
        paddingHorizontal: t.spacing.md,
        paddingTop: t.spacing.sm,
        paddingBottom: t.spacing.sm,
        borderTopWidth: StyleSheet.hairlineWidth,
        borderTopColor: t.colors.borderSoft,
        backgroundColor: t.colors.bg,
      }}
    >
      <TextInput
        testID="composer-input"
        accessibilityLabel="Message the agent"
        value={text}
        onChangeText={setText}
        placeholder={placeholder ?? (disabled ? 'Not connected to the server' : 'Message the agent…')}
        placeholderTextColor={t.colors.muted}
        selectionColor={t.colors.live}
        editable={!disabled}
        multiline
        maxLength={8000}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        onContentSizeChange={(e) => {
          const next = Math.min(132, Math.max(44, Math.ceil(e.nativeEvent.contentSize.height) + 18));
          setHeight(next);
        }}
        onKeyPress={(event) => {
          if (Platform.OS !== 'web') return;
          const native = event.nativeEvent as unknown as { key?: string; shiftKey?: boolean };
          if (native.key === 'Enter' && !native.shiftKey) {
            (event as unknown as { preventDefault?: () => void }).preventDefault?.();
            submit();
          }
        }}
        style={{
          flex: 1,
          minHeight: 44,
          height,
          maxHeight: 132,
          borderRadius: 22,
          borderWidth: 1,
          borderColor: focused ? t.colors.borderStrong : t.colors.border,
          backgroundColor: t.colors.surface,
          color: t.colors.text,
          paddingHorizontal: t.spacing.md,
          paddingTop: Platform.OS === 'ios' ? 11 : 9,
          paddingBottom: Platform.OS === 'ios' ? 11 : 9,
          fontSize: t.fontSize.base,
          lineHeight: 20,
          textAlignVertical: 'top',
        }}
      />
      {busy ? (
        <Pressable
          testID="composer-stop"
          accessibilityRole="button"
          accessibilityLabel="Stop the agent"
          onPress={() => {
            tapFeedback('medium');
            onStop();
          }}
          style={({ pressed }) => ({
            width: 44,
            height: 44,
            borderRadius: 22,
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: pressed ? t.colors.surface3 : t.colors.dangerBg,
            borderWidth: 1,
            borderColor: t.colors.danger,
          })}
        >
          <Ionicons name="stop" size={18} color={t.colors.danger} />
        </Pressable>
      ) : (
        <Pressable
          testID="composer-send"
          accessibilityRole="button"
          accessibilityLabel="Send message"
          accessibilityState={{ disabled: !canSend }}
          disabled={!canSend}
          onPress={submit}
          style={({ pressed }) => ({
            width: 44,
            height: 44,
            borderRadius: 22,
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: pressed ? t.colors.accentHover : t.colors.accent,
            opacity: canSend ? 1 : 0.35,
          })}
        >
          <Ionicons name="arrow-up" size={20} color={t.colors.accentInk} />
        </Pressable>
      )}
    </View>
  );
}
