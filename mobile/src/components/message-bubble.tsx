import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import type { Activity, ChatMessage, ToolActivity } from '../lib/chat/reducer';
import { useAppTheme } from '../theme/theme-provider';
import { MarkdownView, monoFont } from './markdown-view';
import { tapFeedback } from './ui';

function summarizeArgs(args: string): string {
  const flat = args.replace(/\s+/g, ' ').trim();
  if (!flat) return '';
  return flat.length > 60 ? `${flat.slice(0, 57)}…` : flat;
}

function ToolRow({ activity, colors, font, space }: { activity: ToolActivity; colors: ReturnType<typeof useAppTheme>['colors']; font: ReturnType<typeof useAppTheme>['fontSize']; space: ReturnType<typeof useAppTheme>['spacing'] }) {
  const [open, setOpen] = useState(false);
  const statusIcon = activity.running ? null : activity.isError ? (
    <Ionicons name="close-circle" size={16} color={colors.danger} />
  ) : (
    <Ionicons name="checkmark-circle" size={16} color={colors.ok} />
  );
  return (
    <View style={{ gap: space.xs }}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`Tool ${activity.name}${activity.running ? ', running' : activity.isError ? ', failed' : ', done'}. Tap for details.`}
        accessibilityState={{ expanded: open }}
        onPress={() => {
          tapFeedback('light');
          setOpen((v) => !v);
        }}
        style={({ pressed }) => ({
          flexDirection: 'row',
          alignItems: 'center',
          gap: space.sm,
          minHeight: 36,
          paddingHorizontal: space.sm,
          paddingVertical: space.xs,
          borderRadius: 8,
          backgroundColor: pressed ? colors.surface2 : 'transparent',
        })}
      >
        {activity.running ? <ActivityIndicator size="small" color={colors.live} /> : statusIcon}
        <Text style={{ color: activity.isError ? colors.danger : colors.textSoft, fontFamily: monoFont, fontSize: font.xs }} numberOfLines={1}>
          {activity.name}
        </Text>
        <Text style={{ flex: 1, color: colors.muted, fontSize: font.xs }} numberOfLines={1}>
          {summarizeArgs(activity.args)}
        </Text>
        <Ionicons name={open ? 'chevron-up' : 'chevron-down'} size={14} color={colors.muted} />
      </Pressable>
      {open ? (
        <View
          style={{
            marginLeft: space.sm,
            padding: space.sm,
            borderRadius: 8,
            backgroundColor: colors.codeBg,
            borderWidth: StyleSheet.hairlineWidth,
            borderColor: colors.borderSoft,
            gap: space.xs,
          }}
        >
          {activity.args ? (
            <>
              <Text style={{ color: colors.muted, fontSize: font.xs, fontWeight: '600' }}>Arguments</Text>
              <Text selectable style={{ color: colors.textSoft, fontFamily: monoFont, fontSize: font.xs, lineHeight: 17 }}>
                {activity.args.length > 1500 ? `${activity.args.slice(0, 1500)}\n…` : activity.args}
              </Text>
            </>
          ) : null}
          {activity.output ? (
            <>
              <Text style={{ color: colors.muted, fontSize: font.xs, fontWeight: '600', marginTop: space.xs }}>Result</Text>
              <Text selectable style={{ color: activity.isError ? colors.danger : colors.textSoft, fontFamily: monoFont, fontSize: font.xs, lineHeight: 17 }}>
                {activity.output.length > 1500 ? `${activity.output.slice(0, 1500)}\n…` : activity.output}
              </Text>
            </>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

function ActivityTrail({ activities }: { activities: Activity[] }) {
  const t = useAppTheme();
  const running = activities.some((a) => a.kind === 'tool' && a.running);
  const toolCount = activities.filter((a) => a.kind === 'tool').length;
  const [expanded, setExpanded] = useState<boolean | null>(null);
  const open = expanded ?? running;

  if (activities.length === 0) return null;
  const current = [...activities].reverse().find((a) => a.kind === 'tool' && a.running) as ToolActivity | undefined;

  return (
    <View style={{ gap: t.spacing.xs }}>
      {toolCount > 0 ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`${open ? 'Hide' : 'Show'} agent work, ${toolCount} tool ${toolCount === 1 ? 'step' : 'steps'}`}
          accessibilityState={{ expanded: open }}
          onPress={() => {
            tapFeedback('light');
            setExpanded(!open);
          }}
          style={{ flexDirection: 'row', alignItems: 'center', gap: t.spacing.xs, minHeight: 32, alignSelf: 'flex-start' }}
        >
          {running ? (
            <ActivityIndicator size="small" color={t.colors.live} />
          ) : (
            <Ionicons name="construct-outline" size={14} color={t.colors.muted} />
          )}
          <Text style={{ color: running ? t.colors.liveText : t.colors.muted, fontSize: t.fontSize.xs, fontWeight: '600' }}>
            {running && current ? `Running ${current.name}…` : `Worked · ${toolCount} ${toolCount === 1 ? 'step' : 'steps'}`}
          </Text>
          <Ionicons name={open ? 'chevron-up' : 'chevron-down'} size={13} color={t.colors.muted} />
        </Pressable>
      ) : null}
      {open
        ? activities.map((activity) =>
            activity.kind === 'tool' ? (
              <ToolRow key={activity.id} activity={activity} colors={t.colors} font={t.fontSize} space={t.spacing} />
            ) : (
              <Text key={activity.id} style={{ color: t.colors.muted, fontSize: t.fontSize.xs, lineHeight: t.lineHeight.xs, paddingHorizontal: t.spacing.sm }}>
                {activity.text}
              </Text>
            ),
          )
        : null}
    </View>
  );
}

export function MessageBubble({ message, onRetry }: { message: ChatMessage; onRetry?: (message: ChatMessage) => void }) {
  const t = useAppTheme();

  if (message.role === 'user') {
    return (
      <View testID="message-user" style={{ alignItems: 'flex-end', gap: t.spacing.xs }}>
        <View
          style={{
            maxWidth: '86%',
            backgroundColor: t.colors.userBubble,
            borderRadius: t.radius.lg,
            borderBottomRightRadius: t.radius.sm,
            paddingHorizontal: t.spacing.md,
            paddingVertical: t.spacing.sm,
            opacity: message.pending ? 0.72 : 1,
            borderWidth: message.failed ? 1 : 0,
            borderColor: message.failed ? t.colors.danger : 'transparent',
          }}
        >
          <Text selectable style={{ color: t.colors.userBubbleText, fontSize: t.fontSize.base, lineHeight: t.lineHeight.base }}>
            {message.text}
          </Text>
        </View>
        {message.pending ? (
          <Text style={{ color: t.colors.muted, fontSize: t.fontSize.xs }}>Sending…</Text>
        ) : message.failed ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Message not sent. Tap to retry."
            onPress={() => onRetry?.(message)}
            hitSlop={8}
            style={{ flexDirection: 'row', alignItems: 'center', gap: t.spacing.xs, minHeight: 32 }}
          >
            <Ionicons name="refresh" size={14} color={t.colors.danger} />
            <Text style={{ color: t.colors.danger, fontSize: t.fontSize.xs, fontWeight: '600' }}>
              {message.error ?? 'Not sent'} · Tap to retry
            </Text>
          </Pressable>
        ) : null}
      </View>
    );
  }

  const thinking = Boolean(message.streaming) && !message.text && (message.activities ?? []).length === 0;

  return (
    <View testID="message-assistant" style={{ gap: t.spacing.sm, paddingRight: t.spacing.sm }}>
      {message.activities && message.activities.length > 0 ? <ActivityTrail activities={message.activities} /> : null}
      {thinking ? (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm, minHeight: 32 }}>
          <ActivityIndicator size="small" color={t.colors.live} />
          <Text style={{ color: t.colors.muted, fontSize: t.fontSize.sm }}>Thinking…</Text>
        </View>
      ) : null}
      {message.text ? (
        <View>
          <MarkdownView text={message.text} />
          {message.streaming ? (
            <View style={{ width: 7, height: 14, marginTop: 2, borderRadius: 2, backgroundColor: t.colors.live, opacity: 0.85 }} />
          ) : null}
        </View>
      ) : null}
      {message.error ? (
        <View
          style={{
            flexDirection: 'row',
            gap: t.spacing.sm,
            padding: t.spacing.md,
            borderRadius: t.radius.md,
            backgroundColor: t.colors.dangerBg,
          }}
        >
          <Ionicons name="warning-outline" size={18} color={t.colors.danger} />
          <Text selectable style={{ flex: 1, color: t.colors.danger, fontSize: t.fontSize.sm, lineHeight: t.lineHeight.sm }}>
            {message.error}
          </Text>
        </View>
      ) : null}
      {message.notice ? (
        <Text style={{ color: t.colors.muted, fontSize: t.fontSize.xs, fontStyle: 'italic' }}>{message.notice}</Text>
      ) : null}
    </View>
  );
}
