// SPDX-License-Identifier: MIT
#include <stddef.h>
#include <stdio.h>
#include <linux/access_tokenid.h>
#include <linux/android/binder.h>

_Static_assert(sizeof(struct binder_feature_set) == 8, "feature-set ABI");
_Static_assert(sizeof(struct access_token) == 16, "token pair ABI");
_Static_assert(sizeof(struct binder_sender_info) == 24, "sender-info ABI");
_Static_assert(offsetof(struct binder_sender_info, sender_pid_nr) == 16, "PID offset");
_Static_assert(sizeof(ioctl_add_perm_data) == 260, "permission bitmap ABI");
_Static_assert(sizeof(ioctl_set_get_perm_data) == 12, "permission operation ABI");
_Static_assert(offsetof(ioctl_set_get_perm_data, is_granted) == 8, "bool offset");
_Static_assert(ACCESS_TOKENID_GET_TOKENID == 0x80084101U, "GET_TOKEN ioctl");
_Static_assert(ACCESS_TOKENID_SET_TOKENID == 0x40084102U, "SET_TOKEN ioctl");
_Static_assert(ACCESS_TOKENID_GET_FTOKENID == 0x80084103U, "GET_FTOKEN ioctl");
_Static_assert(ACCESS_TOKENID_SET_FTOKENID == 0x40084104U, "SET_FTOKEN ioctl");
_Static_assert(ACCESS_TOKENID_ADD_PERMISSIONS == 0x41044105U, "ADD_PERMISSIONS ioctl");
_Static_assert(ACCESS_TOKENID_REMOVE_PERMISSIONS == 0x40044106U, "REMOVE_PERMISSIONS ioctl");
_Static_assert(ACCESS_TOKENID_GET_PERMISSION == 0x400c4107U, "GET_PERMISSION ioctl");
_Static_assert(ACCESS_TOKENID_SET_PERMISSION == 0x400c4108U, "SET_PERMISSION ioctl");
_Static_assert(BINDER_FEATURE_SET == 0xc008621eU, "BINDER_FEATURE_SET ioctl");
_Static_assert(BINDER_GET_ACCESS_TOKEN == 0xc010621fU, "BINDER_GET_ACCESS_TOKEN ioctl");
_Static_assert(BINDER_GET_SENDER_INFO == 0xc0186220U, "BINDER_GET_SENDER_INFO ioctl");
int main(void)
{
    puts("PASS: OHOS token/Binder ioctl numbers, widths, offsets match the pinned common reference");
    return 0;
}
