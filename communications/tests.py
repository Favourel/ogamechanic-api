from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from communications.models import (
    ChatNotification,
    ChatRoom,
    ChatRoomParticipant,
    Message,
    SupportConversation,
)
from users.models import Role, User

TEST_MIDDLEWARE = [m for m in settings.MIDDLEWARE if "debug_toolbar" not in m]


@override_settings(
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    WHITENOISE_MANIFEST_STRICT=False,
    MIDDLEWARE=TEST_MIDDLEWARE,
)
class RoleScopedChatTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.headers = {"HTTP_X_API_KEY": settings.X_API_KEY}

        self.primary_role, _ = Role.objects.get_or_create(
            name=Role.PRIMARY_USER, defaults={"description": "Primary User"}
        )
        self.merchant_role, _ = Role.objects.get_or_create(
            name=Role.MERCHANT, defaults={"description": "Merchant"}
        )

        self.user_a = User.objects.create_user(
            email="multi_role@test.com",
            password="Password123!",
            first_name="Multi",
            last_name="Role",
            phone_number="08030000001",
        )
        self.user_a.roles.add(self.primary_role, self.merchant_role)
        self.user_a.active_role = self.primary_role
        self.user_a.save()

        self.user_b = User.objects.create_user(
            email="seller_chat@test.com",
            password="Password123!",
            first_name="Seller",
            last_name="User",
            phone_number="08030000002",
        )
        self.user_b.roles.add(self.primary_role, self.merchant_role)
        self.user_b.active_role = self.merchant_role
        self.user_b.save()

        self.rooms_url = reverse("communications:chat-room-list")

    def _post_inbound(self, url, data):
        return self.client.post(
            url,
            data={"requestType": "inbound", "data": data},
            format="json",
            **self.headers,
        )

    def test_chat_rooms_are_scoped_to_active_role(self):
        # 1. User A (active_role=primary_user) creates chat with User B (merchant)
        self.client.force_authenticate(user=self.user_a)
        res1 = self._post_inbound(
            self.rooms_url,
            {"participant_ids": [str(self.user_b.id)]},
        )
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        room1_id = res1.data["data"]["id"]
        self.assertEqual(res1.data["data"]["my_role"], Role.PRIMARY_USER)
        self.assertEqual(res1.data["data"]["other_participant_role"], Role.MERCHANT)

        # User A sees Room 1 while active_role == primary_user
        list_res1 = self.client.get(self.rooms_url, **self.headers)
        self.assertEqual(list_res1.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res1.data["results"]["data"]), 1)
        self.assertEqual(list_res1.data["results"]["data"][0]["id"], room1_id)

        # 2. User A switches active_role to merchant
        self.user_a.active_role = self.merchant_role
        self.user_a.save()

        # Room 1 must NOT appear in merchant's chat list or detail/messages
        list_res_merchant = self.client.get(self.rooms_url, **self.headers)
        self.assertEqual(list_res_merchant.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res_merchant.data["results"]["data"]), 0)

        detail_url = reverse(
            "communications:chat-room-detail", kwargs={"chat_room_id": room1_id}
        )
        self.assertEqual(
            self.client.get(detail_url, **self.headers).status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertFalse(
            ChatRoom.for_user_active_role(self.user_a).filter(id=room1_id).exists()
        )

        # 3. User A (merchant) starts a chat with User B (as primary_user) -> creates Room 2
        res2 = self._post_inbound(
            self.rooms_url,
            {
                "participant_ids": [str(self.user_b.id)],
                "recipient_role": Role.PRIMARY_USER,
            },
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        room2_id = res2.data["data"]["id"]
        self.assertNotEqual(room1_id, room2_id)
        self.assertEqual(res2.data["data"]["my_role"], Role.MERCHANT)
        self.assertEqual(res2.data["data"]["other_participant_role"], Role.PRIMARY_USER)

        # Merchant sees ONLY Room 2
        list_res_merchant_2 = self.client.get(self.rooms_url, **self.headers)
        self.assertEqual(len(list_res_merchant_2.data["results"]["data"]), 1)
        self.assertEqual(list_res_merchant_2.data["results"]["data"][0]["id"], room2_id)

        # Re-posting same role pair returns existing Room 2
        res2_dup = self._post_inbound(
            self.rooms_url,
            {
                "participant_ids": [str(self.user_b.id)],
                "recipient_role": Role.PRIMARY_USER,
            },
        )
        self.assertEqual(res2_dup.status_code, status.HTTP_200_OK)
        self.assertEqual(res2_dup.data["data"]["id"], room2_id)

    def test_chat_notifications_and_support_are_scoped_to_active_role(self):
        room = ChatRoom.objects.create()
        room.participants.add(self.user_a, self.user_b)
        ChatRoomParticipant.objects.create(
            chat_room=room, user=self.user_a, role=self.merchant_role
        )
        msg = Message.objects.create(
            chat_room=room, sender=self.user_b, content="Hello merchant"
        )
        ChatNotification.objects.create(
            user=self.user_a,
            chat_room=room,
            role=self.merchant_role,
            message=msg,
        )

        # Support conversation created as merchant
        SupportConversation.objects.create(
            customer=self.user_a,
            role=self.merchant_role,
            subject="Merchant payout issue",
        )

        # Logged in as primary_user -> should NOT see merchant notifications or support chat
        self.client.force_authenticate(user=self.user_a)
        notif_url = reverse("communications:notification-list")
        support_url = reverse("communications:support-conversation-list")

        self.assertEqual(len(self.client.get(notif_url, **self.headers).data["results"]["data"]), 0)
        self.assertEqual(len(self.client.get(support_url, **self.headers).data["results"]["data"]), 0)

        # Switch to merchant -> sees both
        self.user_a.active_role = self.merchant_role
        self.user_a.save()
        self.assertEqual(len(self.client.get(notif_url, **self.headers).data["results"]["data"]), 1)
        self.assertEqual(len(self.client.get(support_url, **self.headers).data["results"]["data"]), 1)
