import { Ionicons } from '@expo/vector-icons';
import * as Haptics from 'expo-haptics';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import {
  AccessibilityInfo,
  ActivityIndicator,
  Animated,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
  type DimensionValue,
  type StyleProp,
  type TextInputProps,
  type TextStyle,
  type ViewStyle,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { useAppTheme } from '../theme/theme-provider';

export type IconName = React.ComponentProps<typeof Ionicons>['name'];

export function tapFeedback(kind: 'light' | 'medium' | 'success' | 'warning' = 'light') {
  const map = {
    light: Haptics.ImpactFeedbackStyle.Light,
    medium: Haptics.ImpactFeedbackStyle.Medium,
    success: Haptics.NotificationFeedbackType.Success,
    warning: Haptics.NotificationFeedbackType.Warning,
  } as const;
  const run = () => {
    if (kind === 'light' || kind === 'medium') {
      Haptics.impactAsync(map[kind]).catch(() => {});
    } else {
      Haptics.notificationAsync(map[kind]).catch(() => {});
    }
  };
  run();
}

export function Screen({
  children,
  style,
  edges,
}: {
  children: ReactNode;
  style?: StyleProp<ViewStyle>;
  edges?: ('top' | 'bottom' | 'left' | 'right')[];
}) {
  const t = useAppTheme();
  return (
    <SafeAreaView
      edges={edges ?? ['top', 'left', 'right']}
      style={[{ flex: 1, backgroundColor: t.colors.bg }, style]}
    >
      {children}
    </SafeAreaView>
  );
}

type ButtonProps = {
  label: string;
  onPress: () => void;
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
  icon?: IconName;
  disabled?: boolean;
  loading?: boolean;
  compact?: boolean;
  style?: StyleProp<ViewStyle>;
  testID?: string;
  accessibilityLabel?: string;
  haptic?: boolean;
};

export function Button({
  label,
  onPress,
  variant = 'primary',
  icon,
  disabled,
  loading,
  compact,
  style,
  testID,
  accessibilityLabel,
  haptic = true,
}: ButtonProps) {
  const t = useAppTheme();
  const palette: Record<string, { bg: string; fg: string; border: string; pressed: string }> = {
    primary: { bg: t.colors.accent, fg: t.colors.accentInk, border: t.colors.accent, pressed: t.colors.accentHover },
    secondary: { bg: t.colors.surface2, fg: t.colors.text, border: t.colors.border, pressed: t.colors.surface3 },
    ghost: { bg: 'transparent', fg: t.colors.textSoft, border: 'transparent', pressed: t.colors.surface2 },
    danger: { bg: t.colors.dangerBg, fg: t.colors.danger, border: 'transparent', pressed: t.colors.surface3 },
  };
  const p = palette[variant];
  const isDisabled = Boolean(disabled || loading);
  return (
    <Pressable
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ disabled: isDisabled, busy: Boolean(loading) }}
      disabled={isDisabled}
      onPress={() => {
        if (haptic) tapFeedback('light');
        onPress();
      }}
      style={({ pressed }) => [
        {
          minHeight: compact ? t.touchTarget : 48,
          minWidth: t.touchTarget,
          paddingHorizontal: compact ? t.spacing.md : t.spacing.lg,
          borderRadius: t.radius.md,
          backgroundColor: pressed ? p.pressed : p.bg,
          borderWidth: StyleSheet.hairlineWidth,
          borderColor: p.border,
          flexDirection: 'row',
          alignItems: 'center',
          justifyContent: 'center',
          gap: t.spacing.sm,
          opacity: isDisabled ? 0.45 : 1,
        },
        style,
      ]}
    >
      {loading ? (
        <ActivityIndicator size="small" color={p.fg} />
      ) : icon ? (
        <Ionicons name={icon} size={18} color={p.fg} />
      ) : null}
      <Text style={{ color: p.fg, fontSize: 15, fontWeight: '600' }} numberOfLines={1}>
        {label}
      </Text>
    </Pressable>
  );
}

export function IconButton({
  icon,
  label,
  onPress,
  disabled,
  color,
  size = 22,
  testID,
  style,
}: {
  icon: IconName;
  label: string;
  onPress: () => void;
  disabled?: boolean;
  color?: string;
  size?: number;
  testID?: string;
  style?: StyleProp<ViewStyle>;
}) {
  const t = useAppTheme();
  return (
    <Pressable
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: Boolean(disabled) }}
      disabled={disabled}
      hitSlop={8}
      onPress={() => {
        tapFeedback('light');
        onPress();
      }}
      style={({ pressed }) => [
        {
          width: t.touchTarget,
          height: t.touchTarget,
          borderRadius: t.radius.md,
          alignItems: 'center',
          justifyContent: 'center',
          backgroundColor: pressed ? t.colors.surface2 : 'transparent',
          opacity: disabled ? 0.4 : 1,
        },
        style,
      ]}
    >
      <Ionicons name={icon} size={size} color={color ?? t.colors.textSoft} />
    </Pressable>
  );
}

export function Field({
  label,
  error,
  helper,
  inputStyle,
  ...props
}: TextInputProps & {
  label?: string;
  error?: string | null;
  helper?: string;
  inputStyle?: StyleProp<TextStyle>;
}) {
  const t = useAppTheme();
  const [focused, setFocused] = useState(false);
  return (
    <View style={{ gap: t.spacing.xs }}>
      {label ? (
        <Text style={{ color: t.colors.textSoft, fontSize: t.fontSize.sm, fontWeight: '600' }}>{label}</Text>
      ) : null}
      <TextInput
        {...props}
        onFocus={(e) => {
          setFocused(true);
          props.onFocus?.(e);
        }}
        onBlur={(e) => {
          setFocused(false);
          props.onBlur?.(e);
        }}
        placeholderTextColor={t.colors.muted}
        selectionColor={t.colors.live}
        style={[
          {
            minHeight: 48,
            borderRadius: t.radius.md,
            borderWidth: 1,
            borderColor: error ? t.colors.danger : focused ? t.colors.borderStrong : t.colors.border,
            backgroundColor: t.colors.surface,
            color: t.colors.text,
            paddingHorizontal: t.spacing.md,
            paddingVertical: t.spacing.sm,
            fontSize: t.fontSize.base,
          },
          inputStyle,
        ]}
      />
      {error ? (
        <Text style={{ color: t.colors.danger, fontSize: t.fontSize.sm }}>{error}</Text>
      ) : helper ? (
        <Text style={{ color: t.colors.muted, fontSize: t.fontSize.sm, lineHeight: t.lineHeight.sm }}>{helper}</Text>
      ) : null}
    </View>
  );
}

export function Banner({
  kind = 'info',
  text,
  actionLabel,
  onAction,
  icon,
  testID,
}: {
  kind?: 'info' | 'warn' | 'danger' | 'live';
  text: string;
  actionLabel?: string;
  onAction?: () => void;
  icon?: IconName;
  testID?: string;
}) {
  const t = useAppTheme();
  const tones = {
    info: { bg: t.colors.surface2, fg: t.colors.textSoft, icon: icon ?? ('information-circle-outline' as IconName) },
    warn: { bg: t.colors.warnBg, fg: t.colors.warn, icon: icon ?? ('alert-circle-outline' as IconName) },
    danger: { bg: t.colors.dangerBg, fg: t.colors.danger, icon: icon ?? ('warning-outline' as IconName) },
    live: { bg: t.colors.liveBg, fg: t.colors.liveText, icon: icon ?? ('radio-outline' as IconName) },
  }[kind];
  return (
    <View
      testID={testID}
      accessibilityRole={kind === 'danger' || kind === 'warn' ? 'alert' : 'text'}
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        gap: t.spacing.sm,
        paddingHorizontal: t.spacing.md,
        paddingVertical: t.spacing.sm,
        borderRadius: t.radius.md,
        backgroundColor: tones.bg,
      }}
    >
      <Ionicons name={tones.icon} size={18} color={tones.fg} />
      <Text style={{ flex: 1, color: tones.fg, fontSize: t.fontSize.sm, lineHeight: t.lineHeight.sm }}>{text}</Text>
      {actionLabel && onAction ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={actionLabel}
          onPress={onAction}
          hitSlop={8}
          style={{ minHeight: t.touchTarget, justifyContent: 'center', paddingHorizontal: t.spacing.sm }}
        >
          <Text style={{ color: tones.fg, fontSize: t.fontSize.sm, fontWeight: '700', textDecorationLine: 'underline' }}>
            {actionLabel}
          </Text>
        </Pressable>
      ) : null}
    </View>
  );
}

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    let mounted = true;
    AccessibilityInfo.isReduceMotionEnabled()
      .then((value) => {
        if (mounted) setReduced(value);
      })
      .catch(() => {});
    const sub = AccessibilityInfo.addEventListener('reduceMotionChanged', (value) => setReduced(value));
    return () => {
      mounted = false;
      sub.remove();
    };
  }, []);
  return reduced;
}

export function Skeleton({
  width,
  height,
  radius,
  style,
}: {
  width?: DimensionValue;
  height: number;
  radius?: number;
  style?: StyleProp<ViewStyle>;
}) {
  const t = useAppTheme();
  const reduced = useReducedMotion();
  const opacity = useRef(new Animated.Value(0.55)).current;
  useEffect(() => {
    if (reduced) return;
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(opacity, { toValue: 1, duration: 700, useNativeDriver: true }),
        Animated.timing(opacity, { toValue: 0.55, duration: 700, useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [opacity, reduced]);
  return (
    <Animated.View
      style={[
        {
          width: width ?? '100%',
          height,
          borderRadius: radius ?? t.radius.sm,
          backgroundColor: t.colors.surface2,
          opacity,
        },
        style,
      ]}
    />
  );
}

export function Divider() {
  const t = useAppTheme();
  return <View style={{ height: StyleSheet.hairlineWidth, backgroundColor: t.colors.border }} />;
}

export function MutedText({ children, style }: { children: ReactNode; style?: StyleProp<TextStyle> }) {
  const t = useAppTheme();
  return (
    <Text style={[{ color: t.colors.muted, fontSize: t.fontSize.sm, lineHeight: t.lineHeight.sm }, style]}>{children}</Text>
  );
}
