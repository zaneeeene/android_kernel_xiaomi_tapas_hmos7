// SPDX-License-Identifier: MIT
#include <stddef.h>
#include <stdio.h>
#include <linux/access_tokenid.h>
#include <linux/android/binder.h>

_Static_assert(sizeof(struct binder_feature_set) == 8, "feature-set ABI");
_Static_assert(sizeof(struct access_token) == 32, "donor token ABI");
_Static_assert(sizeof(struct binder_sender_info) == 40, "donor sender-info ABI");
_Static_assert(offsetof(struct binder_sender_info, sender_pid_nr) == 32, "donor PID offset");
_Static_assert(offsetof(struct access_token, reserved) == 16, "reserved token offset");
_Static_assert(sizeof(((struct access_token *)0)->reserved) == 16, "reserved token bytes");
_Static_assert(sizeof(((struct binder_sender_info *)0)->sender_pid_nr) == 8, "PID width");
_Static_assert(sizeof(struct access_token_legacy) == 16, "legacy token pair ABI");
_Static_assert(sizeof(struct binder_sender_info_legacy) == 24, "legacy sender-info ABI");
_Static_assert(offsetof(struct binder_sender_info_legacy, sender_pid_nr) == 16, "legacy PID offset");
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
_Static_assert(BINDER_GET_ACCESS_TOKEN == 0xc020621fU, "BINDER_GET_ACCESS_TOKEN ioctl");
_Static_assert(BINDER_GET_SENDER_INFO == 0xc0286220U, "BINDER_GET_SENDER_INFO ioctl");
_Static_assert(BINDER_GET_ACCESS_TOKEN_LEGACY == 0xc010621fU, "legacy token ioctl");
_Static_assert(BINDER_GET_SENDER_INFO_LEGACY == 0xc0186220U, "legacy sender ioctl");
_Static_assert(ACCESS_TOKENID_GET_SPM_VERSION == 0x80044119U, "SPM probe ioctl");
int main(void)
{
    puts("PASS: donor and legacy token/Binder ioctl numbers, widths, offsets match pinned source");
    return 0;
}
