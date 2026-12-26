import { Ionicons } from '@expo/vector-icons';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useRef } from 'react';
import {
  FlatList,
  KeyboardAvoidingView,
  Platform,
  StyleSheet,
  Text,
  View,
  type NativeScrollEvent,
  type NativeSyntheticEvent,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApprovalCard } from '../../components/approval-card';
import { Composer } from '../../components/composer';
import { MessageBubble } from '../../components/message-bubble';
import { Banner, Screen } from '../../components/ui';
import { useChat } from '../../lib/chat/use-chat';
import { useConnection } from '../../lib/connection';
import { useAppTheme } from '../../theme/theme-provider';

export default function ChatScreen() {
  const t = useAppTheme();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const params = useLocalSearchParams<{ id: string }>();
  const sessionId = Array.isArray(params.id) ? params.id[0] : String(params.id ?? '');
  const { connection } = useConnection();
  const chat = useChat(sessionId);
  const { state } = chat;
  const listRef = useRef<FlatList>(null);
  const autoFollow = useRef(true);

  useEffect(() => {
    autoFollow.current = true;
  }, [sessionId]);

  const onScroll = (event: NativeSyntheticEvent<NativeScrollEvent>) => {
    const { contentOffset, contentSize, layoutMeasurement } = event.nativeEvent;
    const distanceFromBottom = contentSize.height - (contentOffset.y + layoutMeasurement.height);
    autoFollow.current = distanceFromBottom < 120;
  };

  const scrolling = state.stream === 'reconnecting' || state.stream === 'offline';

  return (
    <Screen edges={['left', 'right']}>
      <Stack.Screen options={{ title: chat.title || 'Chat' }} />
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        keyboardVerticalOffset={Platform.OS === 'ios' ? 96 : 0}
        style={{ flex: 1 }}
      >
        <FlatList
          ref={listRef}
          testID="chat-list"
          data={state.messages}
          keyExtractor={(item) => item.id}
          renderItem={({ item }) => <MessageBubble message={item} onRetry={(m) => chat.retry(m.id, m.text)} />}
          contentContainerStyle={{ padding: t.spacing.lg, gap: t.spacing.xl, flexGrow: 1 }}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode={Platform.OS === 'ios' ? 'interactive' : 'on-drag'}
          onScroll={onScroll}
          scrollEventThrottle={100}
          onContentSizeChange={() => {
            if (autoFollow.current) listRef.current?.scrollToEnd({ animated: false });
          }}
          ListHeaderComponent={
            <View style={{ gap: t.spacing.sm, marginBottom: t.spacing.sm }}>
              {chat.loadError ? (
                <Banner testID="chat-load-error" kind="warn" text={chat.loadError} actionLabel="Retry" onAction={chat.reload} />
              ) : null}
              {chat.fatal ? (
                <Banner
                  testID="chat-fatal"
                  kind="danger"
                  text={chat.fatal}
                  actionLabel="Chats"
                  onAction={() => router.replace('/')}
                />
              ) : null}
              {!chat.loadError && !chat.fatal && scrolling && chat.snapshotLoaded ? (
                <Banner testID="chat-stream-status" kind="warn" text="Connection lost — reconnecting…" icon="cloud-offline-outline" />
              ) : null}
            </View>
          }
          ListEmptyComponent={
            chat.snapshotLoaded ? (
              <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: t.spacing.md, paddingVertical: t.spacing.xxl }}>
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
                  <Ionicons name="sparkles-outline" size={26} color={t.colors.textSoft} />
                </View>
                <Text style={{ color: t.colors.textStrong, fontSize: t.fontSize.lg, fontWeight: '700', textAlign: 'center' }}>
                  Ask your agent anything
                </Text>
                <Text style={{ color: t.colors.muted, fontSize: t.fontSize.base, lineHeight: t.lineHeight.base, textAlign: 'center', maxWidth: 320 }}>
                  Replies stream in live. Tools that change files or run commands wait in an approval card for your go-ahead.
                </Text>
              </View>
            ) : (
              <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: t.spacing.sm }}>
                <Text style={{ color: t.colors.muted, fontSize: t.fontSize.sm }}>Opening conversation…</Text>
              </View>
            )
          }
        />

        <View style={{ paddingHorizontal: t.spacing.md, gap: t.spacing.sm, backgroundColor: t.colors.bg }}>
          <ApprovalCard approvals={state.approvals} onDecide={(approval, approved) => void chat.approve(approval, approved)} />
          {chat.actionError ? <Banner kind="danger" text={chat.actionError} /> : null}
        </View>

        <View style={{ paddingBottom: insets.bottom, backgroundColor: t.colors.bg }}>
          <Composer
            onSend={chat.send}
            onStop={() => void chat.cancel()}
            busy={chat.busy}
            disabled={!connection || Boolean(chat.fatal)}
          />
        </View>
      </KeyboardAvoidingView>
    </Screen>
  );
}
