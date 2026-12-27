import { Ionicons } from '@expo/vector-icons';
import { Redirect, Stack, useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { Alert, FlatList, Platform, Pressable, RefreshControl, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiError } from '../lib/api/client';
import { streamGlobalEvents } from '../lib/api/stream';
import type { GlobalEvent, SessionSummary } from '../lib/api/types';
import { relativeTime } from '../lib/format';
import { loadSessionsCache, saveSessionsCache } from '../lib/storage/cache';
import { useConnection } from '../lib/connection';
import { useAppTheme } from '../theme/theme-provider';
import { Banner, Button, IconButton, Screen, Skeleton, tapFeedback } from '../components/ui';

function SessionRow({
  session,
  onOpen,
  onMenu,
}: {
  session: SessionSummary;
  onOpen: () => void;
  onMenu: () => void;
}) {
  const t = useAppTheme();
  const active = Boolean(session.active_turn) || session.active === true;
  const subtitle = session.preview?.trim() || (session.message_count > 0 ? `${session.message_count} messages` : 'No messages yet');
  return (
    <View
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        borderRadius: t.radius.lg,
        backgroundColor: t.colors.surface,
        borderWidth: StyleSheet.hairlineWidth,
        borderColor: t.colors.borderSoft,
      }}
    >
      <Pressable
        testID={`session-row-${session.session_id}`}
        accessibilityRole="button"
        accessibilityLabel={`${session.title}. ${subtitle}. ${active ? 'Reply in progress.' : ''}`}
        onPress={() => {
          tapFeedback('light');
          onOpen();
        }}
        style={({ pressed }) => ({
          flex: 1,
          flexDirection: 'row',
          alignItems: 'center',
          gap: t.spacing.md,
          paddingLeft: t.spacing.lg,
          paddingVertical: t.spacing.md,
          minHeight: 64,
          borderRadius: t.radius.lg,
          backgroundColor: pressed ? t.colors.surface2 : 'transparent',
        })}
      >
        <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: active ? t.colors.live : 'transparent' }} />
        <View style={{ flex: 1, gap: 2 }}>
          <Text numberOfLines={1} style={{ color: t.colors.textStrong, fontSize: t.fontSize.base, fontWeight: '600' }}>
            {session.title || 'Untitled chat'}
          </Text>
          <Text numberOfLines={1} style={{ color: t.colors.muted, fontSize: t.fontSize.sm }}>
            {active ? 'Replying now…' : subtitle}
          </Text>
        </View>
        <Text style={{ color: t.colors.muted, fontSize: t.fontSize.xs, fontVariant: ['tabular-nums'] }}>
          {relativeTime(session.updated_at)}
        </Text>
      </Pressable>
      <IconButton icon="ellipsis-horizontal" label={`Options for ${session.title}`} onPress={onMenu} />
    </View>
  );
}

export default function SessionsScreen() {
  const t = useAppTheme();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { ready, connection, api } = useConnection();
  const [sessions, setSessions] = useState<SessionSummary[] | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [creating, setCreating] = useState(false);
  const savingCache = useRef(false);

  const load = useCallback(
    async (spinner: boolean) => {
      if (!connection || !api) return;
      if (spinner) setRefreshing(true);
      try {
        const cached = await loadSessionsCache(connection.baseUrl);
        if (cached && !savingCache.current) {
          setSessions((current) => current ?? cached.sessions);
        }
        const list = await api.listSessions();
        setSessions(list);
        setError(null);
        setOffline(false);
        savingCache.current = true;
        await saveSessionsCache(connection.baseUrl, list);
        savingCache.current = false;
      } catch (err) {
        const isNetwork = err instanceof ApiError && err.status === 0;
        const message = err instanceof Error ? err.message : 'Could not load chats.';
        if (isNetwork) {
          setOffline(true);
          setError(null);
          setSessions((current) => current ?? []);
        } else {
          setError(message);
          setSessions((current) => current ?? []);
        }
      } finally {
        if (spinner) setRefreshing(false);
      }
    },
    [api, connection],
  );

  useFocusEffect(
    useCallback(() => {
      void load(false);
      if (!connection || !api) return;
      const controller = new AbortController();
      let timer: ReturnType<typeof setTimeout> | null = null;
      const scheduleRefresh = () => {
        if (timer) clearTimeout(timer);
        timer = setTimeout(() => {
          timer = null;
          void load(false);
        }, 120);
      };
      const handleEvent = (event: GlobalEvent) => {
        const name = event.event;
        if (name === 'resync') {
          scheduleRefresh();
          return;
        }
        if (name === 'turn_started' && event.session_id) {
          setSessions((current) =>
            (current ?? []).map((s) =>
              s.session_id === event.session_id ? { ...s, active: true } : s,
            ),
          );
          return;
        }
        if (
          (name === 'turn_complete' || name === 'turn_cancelled' || name === 'turn_error') &&
          event.session_id
        ) {
          setSessions((current) =>
            (current ?? []).map((s) =>
              s.session_id === event.session_id ? { ...s, active: false } : s,
            ),
          );
        }
        if (name === 'session_deleted' && event.session_id) {
          setSessions((current) =>
            (current ?? []).filter((s) => s.session_id !== event.session_id),
          );
          return;
        }
        if (name === 'session_updated' && event.session_id) {
          const title = typeof event.data.title === 'string' ? event.data.title : null;
          if (title) {
            setSessions((current) =>
              (current ?? []).map((s) =>
                s.session_id === event.session_id ? { ...s, title } : s,
              ),
            );
          }
        }
        if (
          name === 'user_message' ||
          name === 'session_created' ||
          name === 'session_updated' ||
          name === 'turn_complete' ||
          name === 'turn_cancelled' ||
          name === 'turn_error'
        ) {
          scheduleRefresh();
        }
      };
      void streamGlobalEvents(connection, { onEvent: handleEvent }, { signal: controller.signal });
      return () => {
        controller.abort();
        if (timer) clearTimeout(timer);
      };
    }, [api, connection, load]),
  );

  if (!ready) {
    return (
      <Screen>
        <View style={{ flex: 1, padding: t.spacing.lg, gap: t.spacing.md }}>
          {[0, 1, 2, 3].map((i) => (
            <View key={i} style={{ gap: t.spacing.sm, padding: t.spacing.md, borderRadius: t.radius.lg, backgroundColor: t.colors.surface }}>
              <Skeleton width="60%" height={16} />
              <Skeleton width="85%" height={12} />
            </View>
          ))}
        </View>
      </Screen>
    );
  }

  if (!connection) return <Redirect href="/connect" />;

  const openNewChat = async () => {
    if (!api || creating) return;
    setCreating(true);
    try {
      const snapshot = await api.createSession();
      tapFeedback('success');
      router.push({ pathname: '/chat/[id]', params: { id: snapshot.session_id } });
    } catch (err) {
      Alert.alert('Could not start a chat', err instanceof Error ? err.message : 'Try again in a moment.');
    } finally {
      setCreating(false);
    }
  };

  const rename = (session: SessionSummary) => {
    const apply = async (title: string) => {
      const trimmed = title.trim();
      if (!trimmed || !api) return;
      try {
        await api.renameSession(session.session_id, trimmed);
        setSessions((current) => (current ?? []).map((s) => (s.session_id === session.session_id ? { ...s, title: trimmed } : s)));
      } catch (err) {
        Alert.alert('Could not rename', err instanceof Error ? err.message : 'Try again.');
      }
    };
    if (Platform.OS === 'ios') {
      Alert.prompt('Rename chat', undefined, [
        { text: 'Cancel', style: 'cancel' },
        { text: 'Save', onPress: (value) => void apply(value ?? '') },
      ], 'plain-text', session.custom_title || '');
    } else {
      Alert.alert('Rename chat', 'Renaming is available in the web or desktop app.', [{ text: 'OK' }]);
    }
  };

  const remove = (session: SessionSummary) => {
    Alert.alert('Delete this chat?', 'The conversation is removed for everyone using this server.', [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Delete',
        style: 'destructive',
        onPress: async () => {
          if (!api || !connection) return;
          try {
            await api.deleteSession(session.session_id);
            tapFeedback('warning');
            setSessions((current) => {
              const next = (current ?? []).filter((s) => s.session_id !== session.session_id);
              void saveSessionsCache(connection.baseUrl, next);
              return next;
            });
          } catch (err) {
            Alert.alert('Could not delete', err instanceof Error ? err.message : 'Try again.');
          }
        },
      },
    ]);
  };

  const openMenu = (session: SessionSummary) => {
    const buttons: { text: string; style?: 'cancel' | 'destructive'; onPress?: () => void }[] = [];
    if (Platform.OS === 'ios') buttons.push({ text: 'Rename', onPress: () => rename(session) });
    buttons.push({ text: 'Delete', style: 'destructive', onPress: () => remove(session) });
    buttons.push({ text: 'Cancel', style: 'cancel' });
    Alert.alert(session.title || 'Untitled chat', undefined, buttons);
  };

  const list = sessions ?? [];

  return (
    <Screen edges={['left', 'right']}>
      <Stack.Screen
        options={{
          headerRight: () => (
            <IconButton icon="settings-outline" label="Open settings" onPress={() => router.push('/settings')} />
          ),
        }}
      />
      <FlatList
        data={list}
        keyExtractor={(item) => item.session_id}
        contentContainerStyle={{ padding: t.spacing.lg, paddingBottom: 112, gap: t.spacing.sm, flexGrow: 1 }}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={() => void load(true)} tintColor={t.colors.text} colors={[t.colors.text]} />
        }
        ListHeaderComponent={
          <View style={{ gap: t.spacing.sm, marginBottom: t.spacing.xs }}>
            {offline ? (
              <Banner
                testID="offline-banner"
                kind="warn"
                text="Showing saved chats — the server is not reachable right now."
                actionLabel="Retry"
                onAction={() => void load(false)}
              />
            ) : null}
            {error ? (
              <Banner
                testID="error-banner"
                kind="danger"
                text={error}
                actionLabel="Retry"
                onAction={() => void load(false)}
              />
            ) : null}
          </View>
        }
        renderItem={({ item }) => (
          <SessionRow
            session={item}
            onOpen={() => router.push({ pathname: '/chat/[id]', params: { id: item.session_id } })}
            onMenu={() => openMenu(item)}
          />
        )}
        ListEmptyComponent={
          sessions === null ? (
            <View style={{ gap: t.spacing.sm }}>
              {[0, 1, 2].map((i) => (
                <View key={i} style={{ gap: t.spacing.sm, padding: t.spacing.md, borderRadius: t.radius.lg, backgroundColor: t.colors.surface }}>
                  <Skeleton width="55%" height={16} />
                  <Skeleton width="80%" height={12} />
                </View>
              ))}
            </View>
          ) : (
            <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: t.spacing.md, paddingVertical: t.spacing.xxl, paddingHorizontal: t.spacing.lg }}>
              <View
                style={{
                  width: 56,
                  height: 56,
                  borderRadius: 28,
                  alignItems: 'center',
                  justifyContent: 'center',
                  backgroundColor: t.colors.surface2,
                }}
              >
                <Ionicons name="chatbubbles-outline" size={26} color={t.colors.textSoft} />
              </View>
              <Text style={{ color: t.colors.textStrong, fontSize: t.fontSize.lg, fontWeight: '700', textAlign: 'center' }}>
                No conversations yet
              </Text>
              <Text style={{ color: t.colors.muted, fontSize: t.fontSize.base, lineHeight: t.lineHeight.base, textAlign: 'center', maxWidth: 320 }}>
                Start a chat with your agent. Replies stream live, and anything that needs your permission waits here for an approval.
              </Text>
              <Button label="New chat" icon="add" onPress={() => void openNewChat()} loading={creating} testID="empty-new-chat" style={{ marginTop: t.spacing.sm }} />
            </View>
          )
        }
      />
      <View pointerEvents="box-none" style={{ position: 'absolute', right: t.spacing.lg, bottom: insets.bottom + t.spacing.lg }}>
        <Button
          testID="new-chat"
          label="New chat"
          icon="add"
          onPress={() => void openNewChat()}
          loading={creating}
          style={{ ...t.shadows.high, borderRadius: t.radius.pill, paddingHorizontal: t.spacing.xl, minHeight: 52 }}
        />
      </View>
    </Screen>
  );
}
